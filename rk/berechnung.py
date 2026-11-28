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
# BMF-Schreiben zu den Auslandsreisekosten: Länder ohne eigene Zeile, für die ausdrücklich der Satz eines anderen
# Landes gilt (seit Jahren unverändert). Sie stehen mit in der Länderauswahl; eine eigene Tabellenzeile hat Vorrang.
ZUORDNUNG = {
    "Mikronesien": "Philippinen",
    **{land: "Trinidad und Tobago" for land in (
        "Antigua und Barbuda", "Dominica", "Grenada", "Guyana", "St. Kitts und Nevis", "St. Lucia",
        "St. Vincent und die Grenadinen", "Suriname")},
}

ART_TEXT = {
    "eintaegig": "Eintägig",
    "mitternacht": "Über Mitternacht",
    "keine": "Ohne Pauschale",
    "anreise": "Anreisetag",
    "voll": "Voller Tag",
    "abreise": "Abreisetag",
    "teiltag": "Teiltag",
}
ART_KURZ = {
    "eintaegig": "1 Tag",
    "mitternacht": "1 Tag",
    "keine": "–",
    "anreise": "Anreise",
    "voll": "24 Std.",
    "abreise": "Abreise",
    "teiltag": "Teiltag",
}
# „teiltag“: erster bzw. letzter Tag einer Reise über mehr als zwei Kalendertage ohne Übernachtung
EINTAEGIGE_ARTEN = {"eintaegig", "mitternacht", "keine", "teiltag"}

# Grenzfälle, deren steuerliche Behandlung nicht abschließend geklärt ist. PauschPilot rechnet sie nach der
# naheliegenden Auslegung, zeigt beim Speichern ein Hinweisfenster und bittet um Rücksprache.
GRENZFALL_MITTERNACHT = "rueckkehr_mitternacht"
GRENZFALL_OHNE_UEBERNACHTUNG = "mehrtaegig_ohne_uebernachtung"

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

    def laender(self, jahr: int | None = None, zuordnungen: bool = True):
        """Liste der Länder-Schlüssel (Inland zuerst) für ein Jahr.

        Mit `zuordnungen` kommen die Länder aus `ZUORDNUNG` alphabetisch einsortiert dazu, sofern ihr Zielland im
        Jahr in der Tabelle steht und sie keine eigene Zeile haben."""
        if not self.tabelle:
            return [INLAND]
        if jahr is None or jahr not in self.tabelle:
            jahr = self._naechstes_jahr(jahr or max(self.tabelle))
        zeilen = sorted(
            self.tabelle[jahr].items(),
            key=lambda kv: (kv[0] != INLAND, kv[1].get("sortierung") or 0, kv[0]),
        )
        liste = [k for k, _ in zeilen]
        if zuordnungen:
            vorhanden = set(liste)
            for land, ziel in ZUORDNUNG.items():
                if land in vorhanden or ziel not in vorhanden:
                    continue
                # hinter das letzte Land, das alphabetisch davor liegt (die BMF-Reihenfolge stellt Umlaute teils voran)
                pos = max((i for i, k in enumerate(liste) if k != INLAND and _sortname(k) < _sortname(land)), default=0)
                liste.insert(pos + 1, land)
        return liste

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
        ziel = ZUORDNUNG.get(schluessel)
        if zeile is None and ziel and not any(schluessel in t for t in self.tabelle.values()):
            # Land ohne eigene Zeile, für das laut BMF der Satz eines anderen Landes gilt
            satz = self.get(jahr, ziel)
            satz.hinweise.insert(0, f"Für „{schluessel}“ gilt laut BMF der Satz für {ziel}.")
            return satz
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


def _sortname(name: str) -> str:
    """Vergleichswert für die alphabetische Einordnung (Umlaute wie Grundbuchstaben)."""
    return (name.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss"))


def land_schluessel(land: str, ort: str = "") -> str:
    land = (land or "").strip()
    ort = (ort or "").strip()
    return f"{land} – {ort}" if ort else land


def stunden_am_tag(beginn: datetime, ende: datetime, tag: date) -> float:
    t0 = datetime.combine(tag, time.min)
    t1 = t0 + timedelta(days=1)
    a, b = max(beginn, t0), min(ende, t1)
    return max(0.0, (b - a).total_seconds() / 3600)


def mahlzeiten_wert(tag: dict) -> int:
    """Wert der angehakten Mahlzeiten in Cent (20 % Frühstück, je 40 % Mittag/Abend vom 24-Std.-Satz).

    Mitgezählt werden auch Mahlzeiten, die von einem anderen Kalendertag derselben Reise hierher gehören
    (`weitere_mahlzeiten`, z. B. das Abendessen vor Mitternacht bei einer Reise ohne Übernachtung)."""
    voll = Decimal(tag["voll"])
    anzahl = {k: int(bool(tag.get(k))) for k in ("f", "m", "a")}
    for k, n in (tag.get("weitere_mahlzeiten") or {}).items():
        anzahl[k] = anzahl.get(k, 0) + int(n)
    k = (voll * KUERZUNG_FRUEHSTUECK * anzahl["f"] + voll * KUERZUNG_MITTAG * anzahl["m"]
         + voll * KUERZUNG_ABEND * anzahl["a"])
    return int(k.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def kuerze(tag: dict) -> None:
    """Mahlzeitenkürzung anwenden, nie unter 0 €.

    Bei Unternehmern (`kuerzen` = False) kürzen gestellte Mahlzeiten die Pauschale nicht
    (BMF-Schreiben vom 23.12.2014): Ein Frühstück im Hotelpreis wird dort aus der Hotelrechnung herausgerechnet."""
    brutto = tag["brutto"]
    k = mahlzeiten_wert(tag) if tag.get("kuerzen", True) else 0
    betrag = max(0, brutto - k)
    tag["kuerzung"] = brutto - betrag
    tag["betrag"] = betrag


def _euro_text(cent_betrag: int) -> str:
    return f"{cent_betrag // 100},{cent_betrag % 100:02d} €"


def _datum_text(tag: date) -> str:
    return f"{tag:%d.%m.}"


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
    mahlzeiten_kuerzen: bool = True,
) -> dict:
    """Berechnet eine einzelne Reise. `tage` enthält Angaben je Kalendertag:
    {"2026-03-02": {"land": "...", "f": true, "m": false, "a": false, "u": true}}

    `u` = Übernachtung ohne Hotelrechnung in der Nacht nach diesem Tag (Pauschale des Landes, in dem
    übernachtet wird – das ist das Land des Tages, maßgeblich ist der Ort vor 24 Uhr).
    `naechte_pauschal` ist die frühere Angabe als reine Anzahl (bis Version 1.8); sie gilt nur, wenn
    noch keine Nacht einzeln angegeben ist, und zählt dann ab der ersten Nacht.
    `mahlzeiten_kuerzen` = False bei Reisen von Unternehmern (Betriebsausgaben): Mahlzeiten kürzen dann nicht.

    Grenzfälle (Rückkehr genau um 0:00 Uhr nach mehreren Tagen, mehr als zwei Kalendertage ohne
    Übernachtung) stehen zusätzlich in `grenzfaelle`, damit das Formular nachfragen kann."""
    tage = tage or {}
    if ende <= beginn:
        raise ValueError("Das Ende der Reise muss nach dem Beginn liegen.")
    dauer_h = (ende - beginn).total_seconds() / 3600
    # Rückkehr genau um 0:00 Uhr: Am neuen Kalendertag war niemand mehr unterwegs – die Reise endet mit
    # dem Vortag, und der war ein voller Tag (24 Stunden).
    ende_mitternacht = ende.time() == time.min and ende.date() > beginn.date()
    letzter_tag = ende.date() - timedelta(days=1) if ende_mitternacht else ende.date()
    anzahl = (letzter_tag - beginn.date()).days + 1
    daten = [beginn.date() + timedelta(days=i) for i in range(anzahl)]
    stunden_je_tag = [stunden_am_tag(beginn, ende, d) for d in daten]
    warnungen: list[str] = []
    grenzfaelle: list[dict] = []

    # Ohne Übernachtung über mehr als zwei Kalendertage (z. B. Nachtfahrt): volle Tage mit 24 Stunden
    # bekommen den vollen Satz, die Tage am Anfang und Ende nur bei mehr als 8 Stunden Abwesenheit
    ohne_ue_mehrtaegig = ohne_uebernachtung and anzahl >= 2 and (anzahl > 2 or max(stunden_je_tag) >= 24)
    mitternacht = anzahl == 2 and ohne_uebernachtung and not ohne_ue_mehrtaegig
    if anzahl > 62:
        warnungen.append("Die Reise dauert länger als zwei Monate – bitte Daten prüfen.")

    if anzahl == 1:
        arten = ["eintaegig"]
    elif mitternacht:
        arten = ["keine", "keine"]
        arten[0 if stunden_je_tag[0] >= stunden_je_tag[1] else 1] = "mitternacht"
    elif ohne_ue_mehrtaegig:
        arten = ["voll" if h >= 24 else "teiltag" for h in stunden_je_tag]
        text = (f"Grenzfall: Reise über {anzahl} Kalendertage ohne Übernachtung. PauschPilot setzt den vollen Satz "
                "nur für Tage mit 24 Stunden Abwesenheit an, die übrigen Tage nur bei mehr als 8 Stunden. "
                "Diese Auslegung ist nicht abschließend geklärt.")
        grenzfaelle.append({"art": GRENZFALL_OHNE_UEBERNACHTUNG, "text": text})
        warnungen.append(text)
    elif ende_mitternacht:
        arten = ["anreise"] + ["voll"] * (anzahl - 1)
        text = (f"Grenzfall: Rückkehr genau um 0:00 Uhr. PauschPilot zählt den {_datum_text(letzter_tag)} als "
                f"vollen Tag (24 Stunden) und den {_datum_text(ende.date())} nicht als weiteren Abreisetag. "
                "Diese Auslegung ist nicht abschließend geklärt.")
        grenzfaelle.append({"art": GRENZFALL_MITTERNACHT, "text": text})
        warnungen.append(text)
    else:
        arten = ["anreise"] + ["voll"] * (anzahl - 2) + ["abreise"]

    ergebnis_tage = []
    for i, d in enumerate(daten):
        angabe = tage.get(d.isoformat(), {}) or {}
        land_tag = (angabe.get("land") if laender_tageweise else None) or land
        satz = pauschalen.get(d.year, land_tag)
        art = arten[i]
        hinweise = list(satz.hinweise)
        if art in ("eintaegig", "mitternacht", "teiltag"):
            # eintägig und über Mitternacht zählt die ganze Reise, beim Teiltag nur dieser Kalendertag
            if (stunden_je_tag[i] if art == "teiltag" else dauer_h) > 8:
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

        standard_f = fruehstueck_inkl and anzahl > 1 and not ohne_uebernachtung and i > 0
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
            "nacht_moeglich": anzahl > 1 and not (mitternacht or ohne_ue_mehrtaegig) and i < anzahl - 1,
            "nacht_satz": satz.nacht,
            "u": False,
            "nacht": 0,
            "kuerzen": mahlzeiten_kuerzen,
        }
        ergebnis_tage.append(tag)
        for h in satz.hinweise:
            if h not in warnungen:
                warnungen.append(h)

    # Über Mitternacht ohne Übernachtung gibt es nur eine Pauschale – Mahlzeiten an beiden Kalendertagen kürzen sie
    if mitternacht and mahlzeiten_kuerzen:
        mit_pauschale = next(t for t in ergebnis_tage if t["art"] == "mitternacht")
        ohne = next(t for t in ergebnis_tage if t is not mit_pauschale)
        weitere = {k: 1 for k in ("f", "m", "a") if ohne[k]}
        if weitere:
            mit_pauschale["weitere_mahlzeiten"] = weitere
            ohne_datum = date.fromisoformat(ohne["datum"])
            mit_datum = date.fromisoformat(mit_pauschale["datum"])
            mit_pauschale["hinweise"].append(
                f"Die Mahlzeit am {_datum_text(ohne_datum)} kürzt die Pauschale dieses Tages mit – "
                "bei einer Reise über Mitternacht gibt es nur eine Pauschale.")
            ohne["hinweise"].append(f"Die Mahlzeit an diesem Tag wird bei der Pauschale am "
                                    f"{_datum_text(mit_datum)} abgezogen.")

    for t in ergebnis_tage:
        kuerze(t)

    # Unternehmer: keine Kürzung, aber ein Hinweis, was aus der Hotelrechnung herauszurechnen ist
    if not mahlzeiten_kuerzen:
        mit_mahlzeit = False
        for t in ergebnis_tage:
            wert = mahlzeiten_wert(t)
            if wert:
                mit_mahlzeit = True
                t["hinweise"].append(
                    f"Keine Kürzung (Unternehmer). Steckt die Mahlzeit in einer Hotelrechnung, rechne dort "
                    f"{_euro_text(wert)} als Verpflegung heraus.")
        if mit_mahlzeit:
            warnungen.append(
                "Bei Unternehmern kürzen gestellte Mahlzeiten die Pauschale nicht – auch keine Einladung durch "
                "Kunden (BMF-Schreiben vom 23.12.2014). Ist eine Mahlzeit in einer Hotelrechnung enthalten, "
                "wird sie dort als Verpflegung herausgerechnet.")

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
        "grenzfaelle": grenzfaelle,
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
        "tage_teil": sum(1 for t in ergebnis["tage"]
                         if t["art"] in ("anreise", "abreise", "eintaegig", "mitternacht", "teiltag") and t["brutto"]),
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
