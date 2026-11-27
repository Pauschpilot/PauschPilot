"""Fachlogik zwischen Datenbank und Oberfläche."""
import json
from datetime import date, datetime, timedelta

from .berechnung import Pauschalen, berechne_reise, cent, verrechne_ueberschneidungen
from .db import MITARBEITER_ROLLEN, einstellungen, verbindung, zahl

MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]


def lade_pauschalen() -> Pauschalen:
    con = verbindung()
    return Pauschalen(dict(z) for z in con.execute("SELECT * FROM pauschalen"))


def km_satz_cent(e: dict) -> int:
    try:
        return cent(zahl(e.get("km_satz") or "0,30"))
    except ValueError:
        return 30


def alle_nutzer() -> dict[int, dict]:
    return {z["id"]: dict(z) for z in verbindung().execute("SELECT * FROM nutzer ORDER BY name, benutzername")}


def anzeigename(n: dict | None) -> str:
    if not n:
        return "unbekannt"
    return (n.get("name") or "").strip() or n["benutzername"]


def kurzname(n: dict) -> str:
    """„Max Mustermann“ → „M. Mustermann“ (für Buchungstexte mit 60 Zeichen)."""
    teile = anzeigename(n).split()
    if len(teile) < 2:
        return teile[0] if teile else ""
    return f"{teile[0][0]}. {teile[-1]}"


def ist_mitarbeiter(n: dict | None) -> bool:
    """Angestellte (Nutzer und Assistenz): Erstattung steuerfrei, Reisen brauchen eine Freigabe."""
    return bool(n) and n["rolle"] in MITARBEITER_ROLLEN


def als_arbeitnehmer(n: dict | None, e: dict) -> bool:
    """Mitarbeiter immer; Unternehmer nur, wenn in den Systemeinstellungen „angestellter Geschäftsführer“ gilt."""
    return ist_mitarbeiter(n) or e.get("abrechnungsart") == "arbeitnehmer"


def abrechnungsart(n: dict | None, e: dict) -> str:
    """unternehmer | geschaeftsfuehrer | mitarbeiter – bestimmt Rechtsgrundlage und Text auf dem PDF."""
    if ist_mitarbeiter(n):
        return "mitarbeiter"
    return "geschaeftsfuehrer" if e.get("abrechnungsart") == "arbeitnehmer" else "unternehmer"


def konten_fuer(n: dict | None, e: dict) -> dict:
    if ist_mitarbeiter(n):
        return {"konto_vma": e.get("an_konto_vma", ""), "konto_fahrt": e.get("an_konto_fahrt", ""),
                "konto_uebernachtung": e.get("an_konto_uebernachtung", ""), "gegenkonto": e.get("an_gegenkonto", "")}
    return {k: e.get(k, "") for k in ("konto_vma", "konto_fahrt", "konto_uebernachtung", "gegenkonto")}


def berechne_aus_daten(daten: dict, pauschalen: Pauschalen, e: dict, arbeitnehmer: bool = False) -> dict:
    """Berechnet eine Reise aus einem Datensatz (DB-Zeile oder Formular)."""
    tage = daten.get("tage_json") or "{}"
    if isinstance(tage, str):
        tage = json.loads(tage or "{}")
    return berechne_reise(
        datetime.fromisoformat(daten["beginn"]),
        datetime.fromisoformat(daten["ende"]),
        daten["land"],
        pauschalen,
        ohne_uebernachtung=bool(int(daten.get("ohne_uebernachtung") or 0)),
        fruehstueck_inkl=bool(int(daten.get("fruehstueck_inkl") or 0)),
        tage=tage,
        laender_tageweise=bool(int(daten.get("laender_tageweise") or 0)),
        km=float(daten.get("km") or 0),
        km_satz_cent=km_satz_cent(e),
        naechte_pauschal=int(daten.get("naechte_pauschal") or 0),
        uebernachtung_erlaubt=arbeitnehmer,
        # Nur bei Arbeitnehmern kürzen gestellte Mahlzeiten die Pauschale (§ 9 Abs. 4a Satz 8 EStG),
        # bei Unternehmern nicht (BMF-Schreiben vom 23.12.2014)
        mahlzeiten_kuerzen=arbeitnehmer,
    )


# Ablauf einer Reise. Ampel: rot = Entwurf, gelb = wartet auf Freigabe, grün = freigegeben, aus = storniert
STATUS = {
    "entwurf": {"ampel": "rot", "text": "Entwurf", "hinweis": "noch nicht festgeschrieben"},
    "festgeschrieben": {"ampel": "gelb", "text": "Festgeschrieben", "hinweis": "wartet auf Freigabe"},
    "freigegeben": {"ampel": "gruen", "text": "Freigegeben", "hinweis": "zur Erstattung freigegeben"},
    "storniert": {"ampel": "aus", "text": "Storniert", "hinweis": "nicht mehr gültig"},
}


def alle_reisen(zusatz: dict | None = None, ohne_id: int | None = None, nutzer=None, mit_storniert: bool = False):
    """Lädt Reisen und berechnet sie inkl. der Regeln über mehrere Reisen.

    `nutzer`: None = alle Personen, eine ID oder eine Liste von IDs. Überschneidungen und die
    Dreimonatsfrist gelten immer nur innerhalb der Reisen derselben Person.
    `zusatz` ist eine noch nicht gespeicherte Reise (Formular-Vorschau, mit `nutzer_id`), `ohne_id`
    blendet die gespeicherte Fassung derselben Reise aus. Stornierte Reisen zählen nirgends mit;
    mit `mit_storniert=True` werden sie zur Anzeige trotzdem geliefert."""
    con = verbindung()
    e = einstellungen()
    p = lade_pauschalen()
    personen = alle_nutzer()
    sql, werte = "SELECT * FROM reisen", []
    if nutzer is not None:
        ids = [nutzer] if isinstance(nutzer, int) else list(nutzer)
        if not ids:
            ids = [-1]
        sql += f" WHERE nutzer_id IN ({', '.join('?' for _ in ids)})"
        werte = ids
    zeilen = [dict(z) for z in con.execute(sql + " ORDER BY beginn, id", werte)]
    eintraege = []
    for z in zeilen:
        if ohne_id is not None and z["id"] == ohne_id:
            continue
        if z.get("status") == "storniert" and not mit_storniert:
            continue
        # Ab dem Festschreiben gilt der damals berechnete Stand (wird nicht mehr neu gerechnet)
        fest = (z.get("status", "entwurf") != "entwurf" or z["abrechnung_id"] is not None) and z["ergebnis_json"]
        if fest:
            erg = json.loads(z["ergebnis_json"])
        else:
            try:
                erg = berechne_aus_daten(z, p, e, als_arbeitnehmer(personen.get(z["nutzer_id"]), e))
            except (ValueError, KeyError) as fehler:
                erg = None
                z["fehler"] = str(fehler)
        eintraege.append({"id": z["id"], "nr": z["nr"], "fest": bool(fest), "beginn": z["beginn"],
                          "ergebnis": erg, "daten": z, "nutzer_id": z["nutzer_id"],
                          "status": z.get("status") or "entwurf"})
    if zusatz is not None:
        erg = berechne_aus_daten(zusatz, p, e, als_arbeitnehmer(personen.get(zusatz.get("nutzer_id")), e))
        eintraege.append({"id": 10**9, "nr": "diese Reise", "fest": False, "beginn": zusatz["beginn"],
                          "ergebnis": erg, "daten": zusatz, "nutzer_id": zusatz.get("nutzer_id"), "status": "entwurf"})
    je_person: dict = {}
    for eintrag in eintraege:
        if eintrag["status"] == "storniert":
            continue
        je_person.setdefault(eintrag["nutzer_id"], []).append(eintrag)
    for gruppe in je_person.values():
        verrechne_ueberschneidungen(gruppe)
        for eintrag in gruppe:
            if eintrag["ergebnis"] is not None and not eintrag["fest"]:
                pruefe_dreimonatsfrist(eintrag, gruppe)
    return eintraege


def _ziel_norm(t: str) -> str:
    return " ".join((t or "").lower().replace(",", " ").split())


def pruefe_dreimonatsfrist(eintrag: dict, alle: list[dict]) -> None:
    """Hinweis, wenn an derselben Tätigkeitsstätte seit mehr als drei Monaten an
    durchschnittlich mindestens drei Tagen pro Woche gearbeitet wird."""
    ziel = _ziel_norm(eintrag["daten"]["ziel"])
    if not ziel:
        return
    gleiche = sorted(
        (x for x in alle if _ziel_norm(x["daten"]["ziel"]) == ziel and x["beginn"] <= eintrag["beginn"]),
        key=lambda x: x["beginn"],
    )
    if len(gleiche) < 2:
        return
    serie_start = None
    letzter_tag = None
    tage = 0
    for x in gleiche:
        b = datetime.fromisoformat(x["daten"]["beginn"]).date()
        en = datetime.fromisoformat(x["daten"]["ende"]).date()
        if letzter_tag is None or (b - letzter_tag).days > 28:
            serie_start, tage = b, 0
        tage += (en - b).days + 1
        letzter_tag = max(letzter_tag or en, en)
    start = datetime.fromisoformat(eintrag["daten"]["beginn"]).date()
    grenze = _plus_monate(serie_start, 3)
    wochen = max(1.0, (start - serie_start).days / 7)
    if start >= grenze and tage / wochen >= 3:
        hinweis = (
            f"Dreimonatsfrist prüfen: Seit {serie_start:%d.%m.%Y} regelmäßig in „{eintrag['daten']['ziel']}“ "
            "(mind. 3 Tage pro Woche). Nach drei Monaten an derselben Tätigkeitsstätte entfällt die "
            "Verpflegungspauschale, bis die Tätigkeit dort mindestens vier Wochen unterbrochen war."
        )
        if hinweis not in eintrag["ergebnis"]["warnungen"]:
            eintrag["ergebnis"]["warnungen"].append(hinweis)


def _plus_monate(d: date, monate: int) -> date:
    m = d.month - 1 + monate
    jahr, monat = d.year + m // 12, m % 12 + 1
    tag = min(d.day, [31, 29 if jahr % 4 == 0 and (jahr % 100 or jahr % 400 == 0) else 28, 31, 30, 31,
                      30, 31, 31, 30, 31, 30, 31][monat - 1])
    return date(jahr, monat, tag)


def naechste_nr(beginn: str) -> str:
    jahr = beginn[:4]
    con = verbindung()
    zeilen = con.execute("SELECT nr FROM reisen WHERE nr LIKE ?", (f"R-{jahr}-%",)).fetchall()
    hoechste = 0
    for z in zeilen:
        try:
            hoechste = max(hoechste, int(z["nr"].rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"R-{jahr}-{hoechste + 1:03d}"


def naechste_abrechnungsnr(jahr: int) -> str:
    con = verbindung()
    zeilen = con.execute("SELECT nr FROM abrechnungen WHERE nr LIKE ?", (f"RKA-{jahr}-%",)).fetchall()
    hoechste = 0
    for z in zeilen:
        try:
            hoechste = max(hoechste, int(z["nr"].rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"RKA-{jahr}-{hoechste + 1:03d}"


def wj_beginn(d: date, e: dict) -> date:
    monat = int(e.get("wj_beginn_monat") or 1)
    jahr = d.year if d.month >= monat else d.year - 1
    return date(jahr, monat, 1)


def reisen_im_zeitraum(von: date, bis: date, nutzer_id: int, nur_offene=True):
    """Reisen einer Person, deren Rückkehr im Zeitraum liegt (Belegdatum = Rückreisetag).
    `nur_offene`: nur Reisen, die noch in keiner Abrechnung sind (stornierte nie)."""
    ergebnis = []
    for x in alle_reisen(nutzer=nutzer_id):
        ende = datetime.fromisoformat(x["daten"]["ende"]).date()
        if von <= ende <= bis:
            if nur_offene and x["daten"].get("abrechnung_id"):
                continue
            ergebnis.append(x)
    return ergebnis


def abrechenbar(x: dict, person: dict | None) -> bool:
    """Darf die Reise in eine Abrechnung (PDF/DATEV)? Mitarbeiter-Reisen erst nach der Freigabe,
    Reisen von Unternehmern auch direkt (sie geben sich selbst frei)."""
    if x["status"] == "storniert" or x["daten"].get("abrechnung_id") or x["ergebnis"] is None:
        return False
    return x["status"] == "freigegeben" or not ist_mitarbeiter(person)


def buchungen(reisen: list[dict], e: dict, abrechnungsnr: str, bis: date, reisender: dict | None) -> list[dict]:
    """Buchungssätze für DATEV und die Abrechnung (Konten je nach Rolle des Reisenden)."""
    k = konten_fuer(reisender, e)
    wer = f"{kurzname(reisender)} " if ist_mitarbeiter(reisender) else ""
    posten = []
    for x in reisen:
        erg = x["ergebnis"]
        if erg is None:
            continue
        d = x["daten"]
        b = datetime.fromisoformat(d["beginn"])
        en = datetime.fromisoformat(d["ende"])
        zeitraum = f"{b:%d.%m.}" if b.date() == en.date() else f"{b:%d.%m.}-{en:%d.%m.}"
        s = erg["summen"]
        for art, betrag, konto, text in (
            ("vma", s["vma"], k["konto_vma"], f"VMA {wer}{d['ziel']} {zeitraum}{en:%y}"),
            ("fahrt", s["fahrt"], k["konto_fahrt"], f"Fahrtkosten {wer}{erg['km']:g} km {d['ziel']}"),
            ("uebernachtung", s["uebernachtung"], k["konto_uebernachtung"], f"Übernachtungspauschale {wer}{d['ziel']}"),
        ):
            if betrag:
                posten.append({"art": art, "betrag": betrag, "konto": konto, "gegenkonto": k["gegenkonto"],
                               "datum": en.date(), "beleg": d["nr"], "text": text})
    if e.get("buchung_je") == "monat":
        sammel: dict[tuple, dict] = {}
        namen = {"vma": "Verpflegungsmehraufwand", "fahrt": "Fahrtkosten", "uebernachtung": "Übernachtungspauschalen"}
        for p in posten:
            schl = (p["art"], p["datum"].year, p["datum"].month)
            if schl not in sammel:
                sammel[schl] = dict(p, betrag=0, beleg=abrechnungsnr,
                                    text=f"{namen[p['art']]} {wer}{p['datum']:%m/%Y} lt. {abrechnungsnr}")
            sammel[schl]["betrag"] += p["betrag"]
            sammel[schl]["datum"] = max(sammel[schl]["datum"], p["datum"])
        posten = list(sammel.values())
    return sorted(posten, key=lambda p: (p["datum"], p["beleg"], p["art"]))


def monatsname(jahr: int, monat: int) -> str:
    return f"{MONATE[monat - 1]} {jahr}"


def zeitraum_text(von: date, bis: date) -> str:
    letzter = (date(von.year + (von.month == 12), von.month % 12 + 1, 1) - timedelta(days=1))
    if von.day == 1 and bis == letzter:
        return monatsname(von.year, von.month)
    return f"{von:%d.%m.%Y} – {bis:%d.%m.%Y}"


def standardkonten(skr: str, art: str) -> dict:
    if art == "arbeitnehmer":
        return {"03": {"konto_vma": "4664", "konto_fahrt": "4668", "konto_uebernachtung": "4666", "gegenkonto": "1200"},
                "04": {"konto_vma": "6664", "konto_fahrt": "6668", "konto_uebernachtung": "6660", "gegenkonto": "1800"}}[skr]
    return {"03": {"konto_vma": "4674", "konto_fahrt": "4673", "konto_uebernachtung": "4676", "gegenkonto": "1890"},
            "04": {"konto_vma": "6674", "konto_fahrt": "6673", "konto_uebernachtung": "6680", "gegenkonto": "2180"}}[skr]
