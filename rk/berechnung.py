"""Berechnung der Verpflegungsmehraufwendungen nach § 9 Abs. 4a EStG.

Alle Geldbeträge werden intern in Cent (int) geführt, damit nicht gerundet
werden muss: die Pauschalen sind volle Euro-Beträge, 20 % bzw. 40 % davon
ergeben immer glatte Cent-Beträge.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

INLAND = "Deutschland"
ERSATZLAND = "Luxemburg"  # BMF: für nicht aufgeführte Länder gilt der Satz für Luxemburg

ART_TEXT = {
    "eintaegig": "Eintägig",
    "mitternacht": "Über Mitternacht",
    "keine": "Ohne Pauschale",
    "anreise": "Anreisetag",
    "voll": "Voller Tag",
    "abreise": "Abreisetag",
}
ART_KURZ = {
    "eintaegig": "1 Tag",
    "mitternacht": "1 Tag",
    "keine": "–",
    "anreise": "Anreise",
    "voll": "24 Std.",
    "abreise": "Abreise",
}
EINTAEGIGE_ARTEN = {"eintaegig", "mitternacht", "keine"}

KUERZUNG_FRUEHSTUECK = Decimal("0.20")
KUERZUNG_MITTAG = Decimal("0.40")
KUERZUNG_ABEND = Decimal("0.40")


def cent(euro) -> int:
    """Euro-Betrag (float/str/Decimal) in Cent umrechnen, kaufmännisch gerundet."""
    return int((Decimal(str(euro)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass
class Satz:
    voll: int  # 24 Stunden, Cent
    teil: int  # An-/Abreisetag bzw. mehr als 8 Stunden, Cent
    nacht: int  # Übernachtungspauschale, Cent
    land: str  # tatsächlich verwendeter Schlüssel
    jahr: int  # Jahr der verwendeten Tabelle
    hinweise: list = field(default_factory=list)


class Pauschalen:
    """Nachschlagen der Pauschalen je Jahr und Land."""

    def __init__(self, zeilen):
        # zeilen: Iterable von dicts mit jahr, land, ort, voll, teil, nacht, hinweis
        self.tabelle: dict[int, dict[str, dict]] = {}
        for z in zeilen:
            schluessel = land_schluessel(z["land"], z.get("ort") or "")
            self.tabelle.setdefault(int(z["jahr"]), {})[schluessel] = dict(z)

    def jahre(self):
        return sorted(self.tabelle)

    def laender(self, jahr: int | None = None):
        """Liste der Länder-Schlüssel (Inland zuerst) für ein Jahr."""
        if not self.tabelle:
            return [INLAND]
        if jahr is None or jahr not in self.tabelle:
            jahr = self._naechstes_jahr(jahr or max(self.tabelle))
        zeilen = sorted(
            self.tabelle[jahr].items(),
            key=lambda kv: (kv[0] != INLAND, kv[1].get("sortierung") or 0, kv[0]),
        )
        return [k for k, _ in zeilen]

    def zeile(self, jahr, schluessel):
        return self.tabelle.get(jahr, {}).get(schluessel)

    def _naechstes_jahr(self, jahr: int):
        frueher = [j for j in self.tabelle if j <= jahr]
        if frueher:
            return max(frueher)
        return min(self.tabelle)

    def get(self, jahr: int, schluessel: str) -> Satz:
        hinweise = []
        if not self.tabelle:
            raise ValueError("Es sind keine Pauschalen hinterlegt.")
        tab_jahr = jahr
        zeile = self.zeile(jahr, schluessel)
        if zeile is None:
            # in einem anderen Jahr vorhanden?
            kandidaten = [j for j in self.tabelle if schluessel in self.tabelle[j]]
            if kandidaten:
                frueher = [j for j in kandidaten if j <= jahr]
                tab_jahr = max(frueher) if frueher else min(kandidaten)
                zeile = self.tabelle[tab_jahr][schluessel]
                if schluessel != INLAND or tab_jahr > jahr:
                    hinweise.append(
                        f"Für {jahr} sind noch keine Pauschalen für „{schluessel}“ hinterlegt – "
                        f"Werte aus {tab_jahr} verwendet. Bitte unter „Pauschalen“ prüfen."
                    )
            else:
                tab_jahr = self._naechstes_jahr(jahr)
                zeile = self.tabelle[tab_jahr].get(ERSATZLAND)
                if zeile is None:
                    raise ValueError(f"Keine Pauschale für „{schluessel}“ gefunden.")
                hinweise.append(
                    f"„{schluessel}“ steht nicht in der Tabelle – nach BMF gilt dann der Satz für Luxemburg."
                )
                schluessel = ERSATZLAND
        return Satz(
            voll=cent(zeile["voll"]),
            teil=cent(zeile["teil"]),
            nacht=cent(zeile["nacht"] or 0),
            land=schluessel,
            jahr=tab_jahr,
            hinweise=hinweise,
        )


def land_schluessel(land: str, ort: str = "") -> str:
    land = (land or "").strip()
    ort = (ort or "").strip()
    return f"{land} – {ort}" if ort else land


def stunden_am_tag(beginn: datetime, ende: datetime, tag: date) -> float:
    t0 = datetime.combine(tag, time.min)
    t1 = t0 + timedelta(days=1)
    a, b = max(beginn, t0), min(ende, t1)
    return max(0.0, (b - a).total_seconds() / 3600)


def kuerze(tag: dict) -> None:
    """Mahlzeitenkürzung anwenden (20 % Frühstück, je 40 % Mittag/Abend vom 24-Std.-Satz)."""
    voll = Decimal(tag["voll"])
    k = Decimal(0)
    if tag.get("f"):
        k += voll * KUERZUNG_FRUEHSTUECK
    if tag.get("m"):
        k += voll * KUERZUNG_MITTAG
    if tag.get("a"):
        k += voll * KUERZUNG_ABEND
    k = int(k.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    brutto = tag["brutto"]
    betrag = max(0, brutto - k)
    tag["kuerzung"] = brutto - betrag
    tag["betrag"] = betrag


def berechne_reise(
    beginn: datetime,
    ende: datetime,
    land: str,
    pauschalen: Pauschalen,
    *,
    ohne_uebernachtung: bool = False,
    fruehstueck_inkl: bool = False,
    tage: dict | None = None,
    laender_tageweise: bool = False,
    km: float = 0,
    km_satz_cent: int = 30,
    naechte_pauschal: int = 0,
    uebernachtung_erlaubt: bool = False,
) -> dict:
    """Berechnet eine einzelne Reise. `tage` enthält Angaben je Kalendertag:
    {"2026-03-02": {"land": "...", "f": true, "m": false, "a": false, "u": true}}

    `u` = Übernachtung ohne Hotelrechnung in der Nacht nach diesem Tag (Pauschale des Landes, in dem
    übernachtet wird – das ist das Land des Tages, maßgeblich ist der Ort vor 24 Uhr).
    `naechte_pauschal` ist die frühere Angabe als reine Anzahl (bis Version 1.8); sie gilt nur, wenn
    noch keine Nacht einzeln angegeben ist, und zählt dann ab der ersten Nacht."""
    tage = tage or {}
    if ende <= beginn:
        raise ValueError("Das Ende der Reise muss nach dem Beginn liegen.")
    dauer_h = (ende - beginn).total_seconds() / 3600
    anzahl = (ende.date() - beginn.date()).days + 1
    daten = [beginn.date() + timedelta(days=i) for i in range(anzahl)]
    warnungen: list[str] = []

    mitternacht = anzahl == 2 and ohne_uebernachtung
    if ohne_uebernachtung and anzahl > 2:
        warnungen.append(
            "„Ohne Übernachtung“ gilt nur für Reisen über genau zwei Kalendertage – wurde ignoriert."
        )
    if anzahl > 62:
        warnungen.append("Die Reise dauert länger als zwei Monate – bitte Daten prüfen.")

    if anzahl == 1:
        arten = ["eintaegig"]
    elif mitternacht:
        h0 = stunden_am_tag(beginn, ende, daten[0])
        h1 = stunden_am_tag(beginn, ende, daten[1])
        arten = ["keine", "keine"]
        arten[0 if h0 >= h1 else 1] = "mitternacht"
    else:
        arten = ["anreise"] + ["voll"] * (anzahl - 2) + ["abreise"]

    ergebnis_tage = []
    for i, d in enumerate(daten):
        angabe = tage.get(d.isoformat(), {}) or {}
        land_tag = (angabe.get("land") if laender_tageweise else None) or land
        satz = pauschalen.get(d.year, land_tag)
        art = arten[i]
        hinweise = list(satz.hinweise)
        if art in ("eintaegig", "mitternacht"):
            if dauer_h > 8:
                brutto = satz.teil
            else:
                brutto = 0
                hinweise.append("Abwesenheit nicht länger als 8 Stunden – keine Pauschale.")
            if art == "mitternacht":
                hinweise.append(
                    "Reise ohne Übernachtung über Mitternacht: Die Abwesenheit wird zusammengerechnet "
                    "und dem Tag mit der längeren Abwesenheit zugeordnet."
                )
        elif art == "keine":
            brutto = 0
        elif art in ("anreise", "abreise"):
            brutto = satz.teil
        else:
            brutto = satz.voll

        standard_f = fruehstueck_inkl and anzahl > 1 and not mitternacht and i > 0
        tag = {
            "datum": d.isoformat(),
            "art": art,
            "stunden": round(stunden_am_tag(beginn, ende, d), 2),
            "land": satz.land,
            "land_gewaehlt": land_tag,
            "voll": satz.voll,
            "teil": satz.teil,
            "brutto": brutto,
            "f": bool(angabe.get("f", standard_f)),
            "m": bool(angabe.get("m", False)),
            "a": bool(angabe.get("a", False)),
            "hinweise": hinweise,
            "nacht_moeglich": anzahl > 1 and not mitternacht and i < anzahl - 1,
            "nacht_satz": satz.nacht,
            "u": False,
            "nacht": 0,
        }
        kuerze(tag)
        ergebnis_tage.append(tag)
        for h in satz.hinweise:
            if h not in warnungen:
                warnungen.append(h)

    # Fahrtkosten (eigener Pkw, Kilometersatz)
    km = float(km or 0)
    fahrt = int((Decimal(str(km)) * km_satz_cent).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    # Übernachtungspauschalen je Nacht (nur bei Erstattung an Arbeitnehmer zulässig), jeweils mit dem
    # Pauschbetrag des Landes, in dem übernachtet wird
    einzeln = any("u" in (tage.get(t["datum"]) or {}) for t in ergebnis_tage)
    rest = int(naechte_pauschal or 0)
    for t in ergebnis_tage:
        if not t["nacht_moeglich"]:
            continue
        if einzeln:
            t["u"] = bool((tage.get(t["datum"]) or {}).get("u"))
        elif rest > 0:
            t["u"] = True
            rest -= 1
    gewaehlt = [t for t in ergebnis_tage if t["u"]]
    if gewaehlt and not uebernachtung_erlaubt:
        warnungen.append(
            "Übernachtungspauschalen gibt es nur bei Erstattung an Arbeitnehmer – als Unternehmer "
            "werden Hotelkosten mit Rechnung gebucht. Wurde nicht berücksichtigt."
        )
        for t in gewaehlt:
            t["u"] = False
        gewaehlt = []
    if rest > 0 and not einzeln and uebernachtung_erlaubt:
        warnungen.append("Es sind weniger Übernachtungen möglich als angegeben – Anzahl wurde begrenzt.")
    for t in gewaehlt:
        t["nacht"] = t["nacht_satz"]
    naechte = len(gewaehlt)
    uebernachtung = sum(t["nacht"] for t in gewaehlt)

    ergebnis = {
        "tage": ergebnis_tage,
        "dauer_h": round(dauer_h, 2),
        "anzahl_tage": anzahl,
        "km": km,
        "km_satz_cent": km_satz_cent,
        "naechte": naechte,
        "summen": {},
        "warnungen": warnungen,
    }
    summiere(ergebnis, fahrt=fahrt, uebernachtung=uebernachtung)
    return ergebnis


def summiere(ergebnis: dict, *, fahrt: int | None = None, uebernachtung: int | None = None) -> None:
    s = ergebnis.get("summen") or {}
    if fahrt is None:
        fahrt = s.get("fahrt", 0)
    if uebernachtung is None:
        uebernachtung = s.get("uebernachtung", 0)
    brutto = sum(t["brutto"] for t in ergebnis["tage"])
    kuerzung = sum(t["kuerzung"] for t in ergebnis["tage"])
    vma = sum(t["betrag"] for t in ergebnis["tage"])
    ergebnis["summen"] = {
        "brutto": brutto,
        "kuerzung": kuerzung,
        "vma": vma,
        "fahrt": fahrt,
        "uebernachtung": uebernachtung,
        "gesamt": vma + fahrt + uebernachtung,
        "tage_teil": sum(1 for t in ergebnis["tage"] if t["art"] in ("anreise", "abreise", "eintaegig", "mitternacht") and t["brutto"]),
        "tage_voll": sum(1 for t in ergebnis["tage"] if t["art"] == "voll"),
    }


def verrechne_ueberschneidungen(reisen: list[dict]) -> None:
    """Regeln über mehrere Reisen hinweg (an Ort und Stelle angepasst):

    * Mehrere eintägige Reisen am selben Tag: Abwesenheiten werden zusammengerechnet,
      die Pauschale gibt es nur einmal.
    * Endet eine Reise an dem Tag, an dem die nächste beginnt, wird nur der höhere
      Pauschbetrag angesetzt.

    `reisen`: Liste von dicts mit `id`, `nr`, `fest` (bool) und `ergebnis`. Festgeschriebene
    Reisen werden zuerst verarbeitet und nie verändert.

    Jeder angepasste Tag bekommt zusätzlich `verrechnet` = {"art", "mit": [{"id", "nr"}], "stunden"},
    damit das Formular den Grund auch neben dem Ergebnis anzeigen und auf die andere Reise verlinken kann.
    """
    belegt: dict[str, list[dict]] = {}
    reihenfolge = sorted(reisen, key=lambda r: (not r["fest"], r["beginn"], r["id"]))
    for r in reihenfolge:
        erg = r["ergebnis"]
        if erg is None:
            continue
        geaendert = False
        for tag in erg["tage"]:
            vorher = belegt.get(tag["datum"], [])
            if vorher and not r["fest"]:
                andere = ", ".join(sorted({v["nr"] for v in vorher}))
                mit = [{"id": i, "nr": n} for n, i in sorted({v["nr"]: v["id"] for v in vorher}.items())]
                hoechster = max(v["brutto"] for v in vorher)
                if tag["art"] in EINTAEGIGE_ARTEN and all(v["art"] in EINTAEGIGE_ARTEN for v in vorher):
                    gesamt_h = tag["stunden"] + sum(v["stunden"] for v in vorher)
                    if hoechster > 0:
                        if tag["brutto"]:
                            tag["brutto"] = 0
                            tag["verrechnet"] = {"art": "gleicher_tag", "mit": mit}
                            tag["hinweise"].append(
                                f"Für diesen Tag ist die Pauschale schon bei {andere} berücksichtigt "
                                "(mehrere Reisen am selben Tag)."
                            )
                    elif gesamt_h > 8 and not tag["brutto"]:
                        tag["brutto"] = tag["teil"]
                        tag["verrechnet"] = {"art": "zusammen", "mit": mit, "stunden": round(gesamt_h, 2)}
                        tag["hinweise"] = [h for h in tag["hinweise"] if "nicht länger als 8" not in h]
                        tag["hinweise"].append(
                            f"Abwesenheiten mit {andere} am selben Tag zusammengerechnet "
                            f"({gesamt_h:.1f} Std.) – Pauschale wird hier angesetzt."
                        )
                elif tag["brutto"] and hoechster:
                    if hoechster >= tag["brutto"]:
                        tag["brutto"] = 0
                        tag["verrechnet"] = {"art": "wechsel", "mit": mit}
                        tag["hinweise"].append(
                            f"An diesem Tag endet bzw. beginnt auch {andere}: Es zählt nur der höhere "
                            "Pauschbetrag, der dort schon angesetzt ist."
                        )
                    else:
                        tag["brutto"] -= hoechster
                        tag["verrechnet"] = {"art": "differenz", "mit": mit}
                        tag["hinweise"].append(
                            f"An diesem Tag endet bzw. beginnt auch {andere}: Es zählt nur der höhere "
                            "Pauschbetrag – hier wird nur die Differenz angesetzt."
                        )
                kuerze(tag)
                geaendert = True
            belegt.setdefault(tag["datum"], []).append(
                {"id": r["id"], "nr": r["nr"], "art": tag["art"], "stunden": tag["stunden"], "brutto": tag["brutto"]}
            )
        if geaendert:
            summiere(erg)
