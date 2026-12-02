"""Fachlogik zwischen Datenbank und Oberfläche."""
import calendar
import json
from datetime import date, datetime, timedelta

from .berechnung import Pauschalen, berechne_reise, cent, verrechne_ueberschneidungen
from .db import MITARBEITER_ROLLEN, einstellungen, naechste_laufnummer, schreibsperre, verbindung, zahl
from .formate import euro

MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]


def lade_pauschalen() -> Pauschalen:
    con = verbindung()
    return Pauschalen(dict(z) for z in con.execute("SELECT * FROM pauschalen"))


KM_SATZ_HOECHSTENS = 5  # Euro je Kilometer – gesetzlich sind es 0,30 €; mehr ist ein Tippfehler
KM_HOECHSTENS = 100_000  # Kilometer je Reise


def km_satz_cent(e: dict) -> int:
    try:
        satz = zahl(e.get("km_satz") or "0,30")
    except ValueError:
        return 30
    if not 0 <= satz <= KM_SATZ_HOECHSTENS:
        return 30
    return cent(satz)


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
        pruefe_dreimonatsfrist(gruppe)
    _partner_weg_melden(eintraege, {z["id"]: z for z in zeilen})
    return eintraege


def _partner_weg_melden(eintraege: list[dict], zeilen: dict[int, dict]) -> None:
    """Festgeschriebene Reisen, die mit einer inzwischen stornierten oder gelöschten Reise verrechnet sind
    (Review B5): Ihr Ergebnis stimmt nicht mehr – z. B. fehlt die Pauschale eines Wechseltags, oder eine allein zu
    kurze Reise behält die zusammengerechnete Pauschale. Ändern lässt sich das nur über Storno und Kopie (die Kopie
    wird neu berechnet), deshalb bekommen sie einen Hinweis.

    Gibt es für die stornierte Reise eine gültige Kopie, wird diese mit der festgeschriebenen Reise neu verrechnet;
    stimmt dann etwas nicht, meldet das schon `verrechne_ueberschneidungen` an der Kopie."""
    kopien: dict[int, list[dict]] = {}
    for z in zeilen.values():
        if z.get("kopie_von"):
            kopien.setdefault(z["kopie_von"], []).append(z)

    def ersetzt(reise_id: int) -> bool:
        offen, gesehen = [reise_id], set()
        while offen:
            i = offen.pop()
            for k in kopien.get(i, []):
                if k["status"] != "storniert":
                    return True
                if k["id"] not in gesehen:
                    gesehen.add(k["id"])
                    offen.append(k["id"])
        return False

    for x in eintraege:
        if not x["fest"] or x["status"] == "storniert" or x["ergebnis"] is None:
            continue
        for t in x["ergebnis"]["tage"]:
            weg = []
            for m in (t.get("verrechnet") or {}).get("mit", []):
                partner = zeilen.get(m.get("id"))
                if partner is None:
                    weg.append(f"{m.get('nr')} (gelöscht)")
                elif partner.get("status") == "storniert" and not ersetzt(partner["id"]):
                    weg.append(f"{m.get('nr')} (storniert)")
            if weg:
                text = (f"Am {date.fromisoformat(t['datum']):%d.%m.} mit {', '.join(weg)} verrechnet – das "
                        "festgeschriebene Ergebnis stimmt deshalb nicht mehr. Bitte diese Reise stornieren und als "
                        "Kopie neu erfassen; die Kopie wird neu berechnet.")
                if text not in x["ergebnis"]["warnungen"]:
                    x["ergebnis"]["warnungen"].append(text)


UNTERBRECHUNG_TAGE = 28   # mindestens vier Wochen dazwischen → die Dreimonatsfrist beginnt neu
MINDESTTAGE_JE_WOCHE = 3  # erst ab drei Tagen pro Woche am selben Ort läuft die Dreimonatsfrist


def _ziel_norm(t: str) -> str:
    return " ".join((t or "").lower().replace(",", " ").split())


def erster_tag_nach_dreimonatsfrist(beginn: date) -> date:
    """Erster Tag nach den drei Monaten (§ 9 Abs. 4a Satz 6 EStG, Fristberechnung nach § 188 BGB): der Tag mit
    derselben Zahl im dritten Folgemonat – gibt es ihn nicht, der Erste des Monats danach.
    01.01. → 01.04., 15.01. → 15.04., 31.01. → 01.05."""
    m = beginn.month - 1 + 3
    jahr, monat = beginn.year + m // 12, m % 12 + 1
    letzter = calendar.monthrange(jahr, monat)[1]
    if beginn.day <= letzter:
        return date(jahr, monat, beginn.day)
    return date(jahr, monat, letzter) + timedelta(days=1)


def _serien(tage: list[date]) -> list[list[date]]:
    """Tage an einem Ort in Serien teilen: Eine Unterbrechung von mindestens vier Wochen beginnt eine neue Serie."""
    serien: list[list[date]] = []
    for d in tage:
        if serien and (d - serien[-1][-1]).days <= UNTERBRECHUNG_TAGE:
            serien[-1].append(d)
        else:
            serien.append([d])
    return serien


def _fristbeginn(serie: list[date]) -> date | None:
    """Erster Tag, ab dem die Person innerhalb von sieben Tagen an mindestens drei Tagen dort ist. Solange sie nur an
    ein oder zwei Tagen pro Woche dort ist, beginnt die Frist nicht."""
    tage = set(serie)
    for d in serie:
        if sum(d + timedelta(days=i) in tage for i in range(7)) >= MINDESTTAGE_JE_WOCHE:
            return d
    return None


def _regelmaessig(serie: list[date], beginn: date, grenze: date) -> bool:
    """Während der drei Monate regelmäßig an mindestens drei Tagen pro Woche dort? Gezählt werden nur Kalenderwochen,
    in denen die Person überhaupt dort war (Urlaub oder eine kürzere Pause unterbricht die Frist nicht); in mehr als
    der Hälfte davon müssen es mindestens drei Tage sein."""
    je_woche: dict[tuple[int, int], int] = {}
    for d in serie:
        if beginn <= d < grenze:
            woche = tuple(d.isocalendar())[:2]
            je_woche[woche] = je_woche.get(woche, 0) + 1
    volle = sum(1 for n in je_woche.values() if n >= MINDESTTAGE_JE_WOCHE)
    return bool(je_woche) and volle * 2 > len(je_woche)


FRIST_HINWEIS_REISE = "Dreimonatsfrist prüfen:"  # Anfang des Hinweises zur Reise (so auch in älteren Versionen)
FRIST_HINWEIS_TAG = ("Liegt nach Ablauf der Dreimonatsfrist – hier entfällt die Pauschale in der Regel "
                     "(siehe Hinweis zur Reise).")


def _fristhinweise_entfernen(ergebnis: dict) -> None:
    """Gespeicherte Hinweise zur Dreimonatsfrist einer festgeschriebenen Reise galten für den Stand beim Speichern
    (oder fehlen, weil eine ältere Version festgeschriebene Reisen nicht geprüft hat). Sie werden neu bestimmt."""
    ergebnis["warnungen"] = [w for w in ergebnis.get("warnungen", []) if not w.startswith(FRIST_HINWEIS_REISE)]
    for t in ergebnis["tage"]:
        t.pop("dreimonatsfrist", None)
        t["hinweise"] = [h for h in t.get("hinweise", []) if h != FRIST_HINWEIS_TAG]


def pruefe_dreimonatsfrist(gruppe: list[dict]) -> None:
    """Dreimonatsfrist für alle Reisen einer Person, je Tag geprüft (auch bei einer einzelnen langen Reise und bei
    Reisen, die vor dem Fristende beginnen und danach enden).

    Gleicher Ort = gleiches Reiseziel (Groß-/Kleinschreibung und Kommas egal). Gezählt werden alle Kalendertage der
    Reisen, auch festgeschriebener. Eine Pause von mindestens vier Wochen beginnt die Frist neu. Ein Tag liegt nach
    der Frist, wenn er nach den drei Monaten liegt und die Person in dieser Zeit regelmäßig an mindestens drei Tagen
    pro Woche dort war. PauschPilot kürzt nicht selbst: Jede Reise mit solchen Tagen bekommt einen Hinweis mit den
    betroffenen Tagen und dem Betrag, die Tage selbst einen Vermerk – auch festgeschriebene Reisen (ihre Beträge
    bleiben, wie sie sind)."""
    tage_je_ort: dict[str, set[date]] = {}
    for x in gruppe:
        ziel = _ziel_norm(x["daten"]["ziel"])
        if x["ergebnis"] is None or not ziel:
            continue
        tage_je_ort.setdefault(ziel, set()).update(date.fromisoformat(t["datum"]) for t in x["ergebnis"]["tage"])
    nach_frist: dict[str, dict[date, tuple[date, date]]] = {}  # Ort → Tag → (Fristbeginn, erster Tag danach)
    for ziel, tage in tage_je_ort.items():
        for serie in _serien(sorted(tage)):
            beginn = _fristbeginn(serie)
            if beginn is None:
                continue
            grenze = erster_tag_nach_dreimonatsfrist(beginn)
            if serie[-1] < grenze or not _regelmaessig(serie, beginn, grenze):
                continue
            for d in serie:
                if d >= grenze:
                    nach_frist.setdefault(ziel, {})[d] = (beginn, grenze)
    for x in gruppe:
        if x["ergebnis"] is None:
            continue
        if x["fest"]:
            _fristhinweise_entfernen(x["ergebnis"])
        betroffen = nach_frist.get(_ziel_norm(x["daten"]["ziel"]), {})
        tage = [t for t in x["ergebnis"]["tage"] if date.fromisoformat(t["datum"]) in betroffen and t["betrag"]]
        if not tage:
            continue
        beginn, grenze = betroffen[date.fromisoformat(tage[0]["datum"])]
        for t in tage:
            t["dreimonatsfrist"] = True
            t["hinweise"].append(FRIST_HINWEIS_TAG)
        summe = sum(t["betrag"] for t in tage)
        anzahl = f"{len(tage)} Tag{'e' if len(tage) > 1 else ''}"
        hinweis = (
            f"{FRIST_HINWEIS_REISE} Seit {beginn:%d.%m.%Y} regelmäßig in „{x['daten']['ziel']}“ (mind. 3 Tage pro "
            f"Woche). Die drei Monate endeten am {grenze - timedelta(days=1):%d.%m.%Y}; {anzahl} dieser Reise mit "
            f"zusammen {euro(summe)} liegen danach. Nach drei Monaten an derselben Tätigkeitsstätte entfällt die "
            "Verpflegungspauschale, bis die Tätigkeit dort mindestens vier Wochen unterbrochen war."
        )
        if hinweis not in x["ergebnis"]["warnungen"]:
            x["ergebnis"]["warnungen"].append(hinweis)


def naechste_nr(beginn: str) -> str:
    """Nächste Reisenummer R-JJJJ-NNN. Sperrt die Datenbank bis zum Commit des Aufrufers (gleichzeitig angelegte
    Reisen bekommen so nie dieselbe Nummer)."""
    jahr = beginn[:4]
    con = schreibsperre()
    zeilen = con.execute("SELECT nr FROM reisen WHERE nr LIKE ?", (f"R-{jahr}-%",)).fetchall()
    hoechste = 0
    for z in zeilen:
        try:
            hoechste = max(hoechste, int(z["nr"].rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"R-{jahr}-{naechste_laufnummer(f'R-{jahr}', hoechste):03d}"


def naechste_abrechnungsnr(jahr: int) -> str:
    """Nächste Abrechnungsnummer RKA-JJJJ-NNN (Abrechnungen werden nie gelöscht, nur storniert). Sperrt die
    Datenbank bis zum Commit des Aufrufers."""
    con = schreibsperre()
    zeilen = con.execute("SELECT nr FROM abrechnungen WHERE nr LIKE ?", (f"RKA-{jahr}-%",)).fetchall()
    hoechste = 0
    for z in zeilen:
        try:
            hoechste = max(hoechste, int(z["nr"].rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"RKA-{jahr}-{hoechste + 1:03d}"


def wj_beginn_monat(e: dict) -> int:
    """Monat, in dem das Wirtschaftsjahr beginnt (1 = Kalenderjahr); ungültige Werte gelten als Januar."""
    try:
        monat = int(e.get("wj_beginn_monat") or 1)
    except (TypeError, ValueError):
        return 1
    return monat if 1 <= monat <= 12 else 1


def wj_beginn(d: date, e: dict) -> date:
    monat = wj_beginn_monat(e)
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
