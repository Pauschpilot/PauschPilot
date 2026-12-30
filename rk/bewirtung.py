"""Bewirtungsbelege: Eigenbeleg über eine Bewirtung aus geschäftlichem Anlass (§ 4 Abs. 5 Satz 1 Nr. 2 EStG).

Gedacht für Restaurantrechnungen ohne Vordruck für Bewirtungen, etwa im Ausland. PauschPilot nimmt Ort, Tag,
Teilnehmer, Anlass und Höhe der Aufwendungen auf. Die bewirtende Person schreibt den Beleg fest – das ist ihre
elektronische Unterschrift – und bekommt ein PDF, das sie mit der Rechnung in DATEV Unternehmen online hochlädt.
Anforderungen an digitale Eigenbelege: BMF-Schreiben vom 19.11.2025 (Rn. 19–23). Alle Angaben ohne Gewähr.

Ablauf wie bei Reisen: Entwurf → festgeschrieben (Mitarbeiter, wartet auf Freigabe) → freigegeben, oder storniert.
Unternehmer geben ihre eigenen Belege mit dem Festschreiben gleich frei. Das PDF entsteht mit der Freigabe und bleibt
danach unverändert; ein Storno bekommt eine Kopie mit dem Vermerk STORNIERT."""
import hashlib
import json
import re
import secrets
from datetime import date, timedelta

from . import belegbild, belegtext
from .berechnung import INLAND, ZUORDNUNG, _sortname, cent
from .db import (bewirtungsdatei, datum_streng, jetzt, naechste_laufnummer, protokolliere, schreibsperre,
                 verbindung, zahl)
from .formate import euro

# Ab so vielen Tagen nach der Bewirtung weist PauschPilot beim Festschreiben auf „zeitnah“ hin (keine feste Frist)
ZEITNAH_TAGE = 14
HOECHSTBETRAG = 100_000_000  # 1 Mio. in Cent – größere Beträge sind ein Tippfehler

ZAHLARTEN = {
    "firma": "Firmenkarte oder Firmenkonto",
    "kasse": "Bar aus der Firmenkasse",
    "privat": "Privat bezahlt (wird erstattet)",
}
NACHWEISE = {
    "rechnung": "steht auf der Rechnung",
    "kartenbeleg": "Kartenbeleg",
    "quittung": "Quittung des Empfängers",
    "keiner": "kein Nachweis",
}
WAEHRUNGEN = ["EUR", "CHF", "GBP", "USD", "PLN", "CZK", "DKK", "SEK", "NOK", "HUF", "RON", "TRY", "AED", "CAD",
              "AUD", "CNY", "JPY", "KRW", "INR", "SGD", "MXN", "BRL", "ZAR"]

# Mahlzeit der Bewirtung – bei Arbeitnehmern auf Dienstreise kürzt sie die Verpflegungspauschale (§ 9 Abs. 4a Satz 8
# EStG: Mahlzeit auf Veranlassung des Arbeitgebers, auch bei geschäftlicher Bewirtung), bei Unternehmern nicht
MAHLZEITEN = {"f": "Frühstück", "m": "Mittagessen", "a": "Abendessen"}
KUERZUNG_TEXT = {"f": "20 %", "m": "40 %", "a": "40 %"}

# Anlagen: Foto oder PDF der Rechnung und weitere Nachweise
ANLAGE_ARTEN = {"rechnung": "Rechnung", "kartenbeleg": "Kartenbeleg", "quittung": "Quittung", "sonstiges": "Sonstiges"}
MAX_ANLAGEN = 10

# Ampel wie bei den Reisen, nur mit eigenen Erklärungen
STATUS = {
    "entwurf": {"ampel": "rot", "text": "Entwurf", "hinweis": "noch nicht festgeschrieben"},
    "festgeschrieben": {"ampel": "gelb", "text": "Festgeschrieben", "hinweis": "unterschrieben, wartet auf Freigabe"},
    "freigegeben": {"ampel": "gruen", "text": "Freigegeben", "hinweis": "gültig, das PDF steht bereit"},
    "storniert": {"ampel": "aus", "text": "Storniert", "hinweis": "nicht mehr gültig"},
}

# Anlässe, die das Finanzamt zu allgemein findet (Hinweis, kein Fehler)
ANLASS_ALLGEMEIN = {"geschäftsessen", "geschäftliches essen", "arbeitsessen", "besprechung", "geschäftsbesprechung",
                    "kundenpflege", "kundengespräch", "geschäftlich", "geschäftlicher anlass", "meeting", "essen",
                    "bewirtung", "geschäftsfreunde", "kundenbesuch", "projekt", "abendessen", "mittagessen"}


def _einzeilig(text) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in (text or "")).split())


def laender() -> list[str]:
    """Länder für die Auswahl: Deutschland zuerst, dann alle Länder der Pauschalen-Tabellen ohne Städte."""
    namen = {z[0] for z in verbindung().execute("SELECT DISTINCT land FROM pauschalen")} | set(ZUORDNUNG)
    namen.discard(INLAND)
    return [INLAND] + sorted(namen, key=_sortname)


def naechste_nr(jahr: int) -> str:
    """Nächste Belegnummer BWB-JJJJ-NNN; sperrt die Datenbank bis zum Commit des Aufrufers (siehe schreibsperre)."""
    hoechste = 0
    for (nr,) in schreibsperre().execute("SELECT nr FROM bewirtungen WHERE nr LIKE ?", (f"BWB-{jahr}-%",)):
        try:
            hoechste = max(hoechste, int(nr.rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"BWB-{jahr}-{naechste_laufnummer(f'BWB-{jahr}', hoechste):03d}"


def teilnehmer_aus_text(text) -> list[dict]:
    """Je Zeile eine Person: „Name, Firma“ – die Firma ist freiwillig."""
    liste = []
    for zeile in (text or "").splitlines():
        zeile = _einzeilig(zeile)
        if not zeile:
            continue
        name, _, firma = zeile.partition(",")
        liste.append({"name": name.strip()[:80], "firma": firma.strip()[:120]})
    return liste


def teilnehmer(z: dict) -> list[dict]:
    try:
        liste = json.loads(z.get("teilnehmer_json") or "[]")
    except json.JSONDecodeError:
        return []
    return [{"name": str(t.get("name", "")), "firma": str(t.get("firma", ""))} for t in liste if isinstance(t, dict)]


def teilnehmer_text(z: dict) -> str:
    return "\n".join(t["name"] + (f", {t['firma']}" if t["firma"] else "") for t in teilnehmer(z))


def anzahl_personen(z: dict) -> int:
    return len(teilnehmer(z)) + (1 if z.get("selbst_dabei") else 0)


def geld(betrag, waehrung="EUR") -> str:
    if (waehrung or "EUR") == "EUR":
        return euro(betrag)
    return f"{euro(betrag, False)} {waehrung}"


def gesamt(z: dict) -> int:
    """Rechnungsbetrag plus Trinkgeld in der Währung der Rechnung."""
    return int(z.get("betrag") or 0) + int(z.get("trinkgeld") or 0)


def gesamt_eur(z: dict) -> int:
    """Gesamtbetrag in Euro – bei fremder Währung der angegebene Euro-Betrag."""
    if (z.get("waehrung") or "EUR") == "EUR":
        return gesamt(z)
    return int(z.get("betrag_eur") or 0)


def _betrag(text, name: str, fehler: list) -> int:
    try:
        wert = cent(zahl(text))
    except (ValueError, ArithmeticError):
        fehler.append(f"{name} ist keine gültige Zahl.")
        return 0
    if wert < 0:
        fehler.append(f"{name} darf nicht negativ sein.")
        return 0
    if wert >= HOECHSTBETRAG:
        fehler.append(f"{name} ist ungewöhnlich hoch – bitte prüfen.")
        return 0
    return wert


def formular_daten(form) -> tuple[dict, list[str], list[str]]:
    """Liest das Formular. Liefert (Daten, Fehler, Hinweise). Fehler verhindern das Speichern, Hinweise nicht."""
    fehler, hinweise = [], []
    d = {
        "tag": (form.get("tag") or "").strip()[:10],
        "lokal": _einzeilig(form.get("lokal"))[:120],
        "anschrift": _einzeilig(form.get("anschrift"))[:200],
        "land": _einzeilig(form.get("land"))[:80] or INLAND,
        "anlass": _einzeilig(form.get("anlass"))[:300],
        "selbst_dabei": 1 if form.get("selbst_dabei") else 0,
        "waehrung": (_einzeilig(form.get("waehrung")) or "EUR").upper()[:20],
        "trinkgeld_nachweis": form.get("trinkgeld_nachweis") if form.get("trinkgeld_nachweis") in NACHWEISE else "",
        "zahlart": form.get("zahlart") if form.get("zahlart") in ZAHLARTEN else "firma",
        "rechnung_nr": _einzeilig(form.get("rechnung_nr"))[:60],
        "handschriftlich": 1 if form.get("handschriftlich") else 0,
        "begruendung": (form.get("begruendung") or "").strip()[:600],
        "notiz": (form.get("notiz") or "").strip()[:1000],
        "mahlzeit": form.get("mahlzeit") if form.get("mahlzeit") in MAHLZEITEN else "",
    }
    try:
        tag = datum_streng(d["tag"])
        if tag > date.today() + timedelta(days=1):
            fehler.append("Der Tag der Bewirtung liegt in der Zukunft.")
        elif tag.year < 2000:
            fehler.append("Der Tag der Bewirtung ist ungültig.")
    except ValueError:
        fehler.append("Bitte den Tag der Bewirtung angeben.")
    if not d["lokal"]:
        fehler.append("Bitte den Namen des Lokals angeben – er gehört zum Ort der Bewirtung.")
    if not d["anschrift"]:
        fehler.append("Bitte die Anschrift des Lokals angeben – sie gehört zum Ort der Bewirtung.")
    liste = teilnehmer_aus_text(form.get("teilnehmer"))
    if not liste:
        fehler.append("Bitte die bewirteten Personen angeben, je Zeile eine Person.")
    elif any(not t["name"] for t in liste):
        fehler.append("Jede Zeile bei den bewirteten Personen braucht einen Namen vor dem Komma.")
    elif len(liste) > 100:
        fehler.append("Höchstens 100 bewirtete Personen je Beleg.")
    d["teilnehmer_json"] = json.dumps(liste, ensure_ascii=False)
    if not d["anlass"]:
        fehler.append("Bitte den Anlass der Bewirtung angeben – das Finanzamt verlangt ihn konkret.")
    elif d["anlass"].lower().strip(" .!") in ANLASS_ALLGEMEIN:
        hinweise.append(f"Der Anlass „{d['anlass']}“ ist sehr allgemein. Das Finanzamt verlangt ihn konkret, z. B. "
                        "„Abstimmung Abnahme Messanlage mit Muster Messtechnik GmbH“.")
    if not re.fullmatch(r"[A-Z]{3}", d["waehrung"]):
        fehler.append("Bitte die Währung als Kürzel mit drei Buchstaben angeben, z. B. EUR oder CHF.")
        d["waehrung"] = "EUR"
    d["betrag"] = _betrag(form.get("betrag"), "Der Rechnungsbetrag", fehler)
    d["trinkgeld"] = _betrag(form.get("trinkgeld"), "Das Trinkgeld", fehler)
    if not d["betrag"] and not any(f.startswith("Der Rechnungsbetrag") for f in fehler):
        fehler.append("Bitte den Rechnungsbetrag angeben.")
    d["betrag_eur"] = None
    if d["waehrung"] != "EUR":
        d["betrag_eur"] = _betrag(form.get("betrag_eur"), "Der Betrag in Euro", fehler) or None
        if not d["betrag_eur"] and not any(f.startswith("Der Betrag in Euro") for f in fehler):
            fehler.append("Bei fremder Währung bitte den Gesamtbetrag in Euro angeben, z. B. laut Kreditkartenabrechnung.")
    if d["trinkgeld"]:
        if not d["trinkgeld_nachweis"]:
            fehler.append("Bitte angeben, wie das Trinkgeld nachgewiesen ist.")
        elif d["trinkgeld_nachweis"] == "keiner":
            hinweise.append("Ohne Nachweis erkennt das Finanzamt das Trinkgeld oft nicht an. Lass es dir möglichst auf "
                            "der Rechnung quittieren oder heb den Kartenbeleg auf.")
    else:
        d["trinkgeld_nachweis"] = ""
    if d["handschriftlich"]:
        if not d["begruendung"]:
            fehler.append("Bei einer handschriftlichen Rechnung bitte begründen, warum es keine maschinell erstellte gab.")
        if d["land"] == INLAND:
            hinweise.append("In Deutschland muss die Rechnung in der Regel mit der Kasse erstellt sein. Eine handschriftliche "
                            "Rechnung reicht hier meist nicht für den Abzug als Betriebsausgabe.")
    else:
        d["begruendung"] = ""
    return d, fehler, hinweise


def _datum(wert) -> date:
    return date.fromisoformat(str(wert)[:10])


def reise_text(r: dict) -> str:
    """„R-2026-012 · 20.11.–22.11.2026 · Zürich (Schweiz)“ für Auswahl und Beleg."""
    b, e = _datum(r["beginn"]), _datum(r["ende"])
    zeit = f"{b:%d.%m.%Y}" if b == e else f"{b:%d.%m.}–{e:%d.%m.%Y}"
    ort = r["ziel"] + (f" ({r['land']})" if r["land"] != INLAND else "")
    return f"{r['nr']} · {zeit} · {ort}"


def reisen_zur_auswahl(nutzer_id: int, aktuell: int | None = None) -> list[dict]:
    """Reisen der Person für die Auswahl: nicht storniert, aus den letzten 13 Monaten, neueste zuerst."""
    grenze = (date.today() - timedelta(days=400)).isoformat()
    zeilen = [dict(z) for z in verbindung().execute(
        "SELECT * FROM reisen WHERE nutzer_id = ? AND status != 'storniert' AND (ende >= ? OR id = ?) "
        "ORDER BY beginn DESC LIMIT 80", (nutzer_id, grenze, aktuell or -1))]
    return [dict(z, text=reise_text(z)) for z in zeilen]


def reise_pruefen(reise_id: int | None, nutzer_id: int, tag: str) -> str | None:
    """Fehlertext, wenn die gewählte Reise nicht zum Beleg passt, sonst None."""
    if not reise_id:
        return None
    r = verbindung().execute("SELECT * FROM reisen WHERE id = ?", (reise_id,)).fetchone()
    if r is None or r["nutzer_id"] != nutzer_id:
        return "Die gewählte Reise gibt es nicht oder sie gehört einer anderen Person."
    if r["status"] == "storniert":
        return f"Reise {r['nr']} ist storniert. Bitte die gültige Reise wählen."
    try:
        if not _datum(r["beginn"]) <= _datum(tag) <= _datum(r["ende"]):
            return f"Der Tag der Bewirtung liegt nicht in der Reise {r['nr']} ({reise_text(dict(r)).split(' · ')[1]})."
    except ValueError:
        return None  # Fehler beim Tag meldet schon formular_daten
    return None


def gueltige_reise(r: dict) -> dict | None:
    """Zu einer stornierten Reise die gültige Kopie – auch über mehrere Kopien hinweg (neueste zuerst).
    Für eine gültige Reise sie selbst; gibt es keine gültige Kopie, None."""
    con = verbindung()
    aktuell, gesehen = r, set()
    while aktuell["status"] == "storniert":
        gesehen.add(aktuell["id"])
        kopie = con.execute("SELECT * FROM reisen WHERE kopie_von = ? AND nutzer_id = ? "
                            "ORDER BY status = 'storniert', id DESC LIMIT 1", (aktuell["id"], r["nutzer_id"])).fetchone()
        if kopie is None or kopie["id"] in gesehen or len(gesehen) > 50:
            return None
        aktuell = dict(kopie)
    return aktuell


def reise_zum_beleg(z: dict) -> tuple[dict | None, dict | None]:
    """(Reise, ersetzte Reise) zu einem Beleg. Ist die verknüpfte Reise storniert und gibt es eine gültige Kopie,
    gilt die Kopie, und die stornierte steht als zweiter Wert da. Ohne gültige Kopie: die stornierte selbst."""
    if not z.get("reise_id"):
        return None, None
    zeile = verbindung().execute("SELECT * FROM reisen WHERE id = ?", (z["reise_id"],)).fetchone()
    if zeile is None:
        return None, None
    r = dict(zeile)
    if r["status"] != "storniert":
        return r, None
    gueltig = gueltige_reise(r)
    return (gueltig, r) if gueltig else (r, None)


def tag_in_reise(r: dict, tag: str) -> bool:
    try:
        return _datum(r["beginn"]) <= _datum(tag) <= _datum(r["ende"])
    except ValueError:
        return False


def belege_zur_reise(r: dict) -> list[dict]:
    """Gültige Bewirtungsbelege, die zu dieser Reise gehören – auch solche, die noch auf eine stornierte
    Vorgängerin zeigen, deren gültige Kopie diese Reise ist."""
    con = verbindung()
    ids, vorgaenger = [r["id"]], r.get("kopie_von")
    while vorgaenger and vorgaenger not in ids and len(ids) < 50:
        v = con.execute("SELECT id, status, kopie_von FROM reisen WHERE id = ?", (vorgaenger,)).fetchone()
        if v is None or v["status"] != "storniert":
            break
        ids.append(v["id"])
        vorgaenger = v["kopie_von"]
    belege = []
    for z in con.execute(f"SELECT * FROM bewirtungen WHERE reise_id IN ({', '.join('?' for _ in ids)}) "
                         "AND status != 'storniert' ORDER BY tag, id", ids):
        z = dict(z)
        zugehoerig, _ = reise_zum_beleg(z)
        if zugehoerig is not None and zugehoerig["id"] == r["id"]:
            belege.append(z)
    return belege


def offene_mahlzeit(z: dict, r: dict) -> bool:
    """Hat die Bewirtung eine Mahlzeit, die in der (gültigen) Reise am Tag fehlt? Nur sinnvoll bei Arbeitnehmern."""
    return (bool(z.get("selbst_dabei")) and z.get("mahlzeit") in MAHLZEITEN and r["status"] != "storniert"
            and tag_in_reise(r, z["tag"]) and not mahlzeit_angekreuzt(r, z["tag"], z["mahlzeit"]))


def offene_mahlzeiten(reisen: list[dict]) -> dict[int, list[dict]]:
    """Je Reise die Bewirtungen, deren Mahlzeit dort nicht angekreuzt ist (für Warnungen in Listen)."""
    ergebnis = {}
    for r in reisen:
        for z in belege_zur_reise(r):
            if offene_mahlzeit(z, r):
                ergebnis.setdefault(r["id"], []).append(
                    {"id": z["id"], "nr": z["nr"], "tag": z["tag"], "mahlzeit": MAHLZEITEN[z["mahlzeit"]],
                     "text": f"Bewirtungsbeleg {z['nr']}: {MAHLZEITEN[z['mahlzeit']]} am {_datum(z['tag']):%d.%m.%Y} "
                             "nicht angekreuzt – die Pauschale ist zu hoch."})
    return ergebnis


def mahlzeit_angekreuzt(r: dict, tag: str, mahlzeit: str) -> bool:
    """Steht die Mahlzeit an diesem Tag in der Reise? Frühstück im Hotelpreis zählt ab dem zweiten Tag mit."""
    try:
        angabe = (json.loads(r.get("tage_json") or "{}") or {}).get(tag) or {}
    except json.JSONDecodeError:
        angabe = {}
    if mahlzeit in angabe:
        return bool(angabe[mahlzeit])
    return mahlzeit == "f" and bool(r.get("fruehstueck_inkl")) and _datum(tag) > _datum(r["beginn"])


def mahlzeit_ankreuzen(r: dict, tag: str, mahlzeit: str, beleg_nr: str) -> None:
    """Mahlzeit am Tag der Bewirtung in der Reise (Entwurf) ankreuzen."""
    tage = json.loads(r.get("tage_json") or "{}") or {}
    tage.setdefault(tag, {})[mahlzeit] = True
    neu = json.dumps(tage, ensure_ascii=False)
    verbindung().execute("UPDATE reisen SET tage_json = ?, geaendert = ? WHERE id = ?", (neu, jetzt(), r["id"]))
    protokolliere("Reise geändert", r["nr"], {"vorher": {"tage_json": r.get("tage_json")}, "nachher": {"tage_json": neu},
                                             "grund": f"{MAHLZEITEN[mahlzeit]} aus Bewirtungsbeleg {beleg_nr}"})


def festschreib_hinweise(z: dict) -> list[str]:
    """Hinweise beim Festschreiben (verhindern es nicht)."""
    hinweise = []
    if not any(a["art"] == "rechnung" for a in anlagen(z["id"])):
        hinweise.append(f"Es ist kein Foto der Rechnung angehängt. Schreib die Belegnummer {z['nr']} auf die "
                        "Papierrechnung und bewahr sie zusammen mit dem Bewirtungsbeleg auf.")
    try:
        alter = (date.today() - date.fromisoformat(z["tag"])).days
    except (TypeError, ValueError):
        alter = 0
    if alter > ZEITNAH_TAGE:
        hinweise.append(f"Die Bewirtung liegt {alter} Tage zurück. Das Finanzamt verlangt die Angaben zeitnah – "
                        "schreib Bewirtungsbelege möglichst bald nach dem Essen fest.")
    return hinweise


def pdf_name(z: dict) -> str:
    return f"{z['nr']}_Bewirtungsbeleg_{z['tag']}.pdf"


def storno_name(z: dict) -> str:
    return f"{z['nr']}_Bewirtungsbeleg_{z['tag']}_STORNIERT.pdf"


def vorschlaege(nutzer_id: int | None) -> dict:
    """Eingabehilfen aus früheren Belegen – für Mitarbeiter nur aus den eigenen."""
    con = verbindung()
    filter_, werte = ("", []) if nutzer_id is None else (" AND nutzer_id = ?", [nutzer_id])
    return {feld: [z[0] for z in con.execute(
        f"SELECT {feld}, MAX(id) m FROM bewirtungen WHERE {feld} != ''{filter_} GROUP BY {feld} "
        "ORDER BY m DESC LIMIT 40", werte)] for feld in ("lokal", "anschrift", "anlass")}


# ---------------------------------------------------------------- Anlagen (Foto oder PDF der Rechnung)
def _stand(ecken_json, drehung, farbe) -> str:
    """Kennzeichen für den Stand der aufbereiteten Fassung: für Bild-Adressen und den erkannten Text."""
    return hashlib.sha256(f"{ecken_json}|{drehung}|{farbe}".encode()).hexdigest()[:10]


def _anlage(z) -> dict:
    """Zeile mit Text zur Art und dem Stand der aufbereiteten Fassung."""
    return dict(z, art_text=ANLAGE_ARTEN.get(z["art"], z["art"]), stand=_stand(z["ecken_json"], z["drehung"], z["farbe"]))


def anlagen(bewirtung_id: int) -> list[dict]:
    return [_anlage(z) for z in verbindung().execute(
        "SELECT * FROM bewirtung_dateien WHERE bewirtung_id = ? ORDER BY id", (bewirtung_id,))]


def anlage_laden(bewirtung_id: int, anlage_id: int) -> dict | None:
    z = verbindung().execute("SELECT * FROM bewirtung_dateien WHERE id = ? AND bewirtung_id = ?",
                             (anlage_id, bewirtung_id)).fetchone()
    return _anlage(z) if z else None


def anlage_pfad(name):
    """Pfad einer vorhandenen Datei im Ordner „bewirtungen“, sonst None."""
    pfad = bewirtungsdatei(name)
    return pfad if pfad is not None and pfad.is_file() else None


def _schreiben(name: str, daten: bytes) -> None:
    pfad = bewirtungsdatei(name)
    if pfad is None:
        raise ValueError(f"ungültiger Dateiname {name}")
    pfad.write_bytes(daten)


def _entfernen(*namen) -> None:
    for name in namen:
        pfad = bewirtungsdatei(name) if name else None
        if pfad is not None:
            pfad.unlink(missing_ok=True)


def anlage_hinzufuegen(z: dict, daten: bytes, dateiname: str, art: str) -> tuple[dict, list[str]]:
    """Datei prüfen und ablegen. Fotos: Ränder erkennen, Ansicht und aufbereitete Fassung erzeugen.
    Liefert (Anlage, Hinweise). Wirft belegbild.BildFehler mit verständlichem Text."""
    con = verbindung()
    if con.execute("SELECT COUNT(*) FROM bewirtung_dateien WHERE bewirtung_id = ?", (z["id"],)).fetchone()[0] \
            >= MAX_ANLAGEN:
        raise belegbild.BildFehler(f"Höchstens {MAX_ANLAGEN} Dateien je Beleg.")
    typ = belegbild.art(daten)
    art = art if art in ANLAGE_ARTEN else "rechnung"
    stamm = f"{z['nr']}_anlage_{secrets.token_hex(4)}"
    hinweise = []
    werte = {"bewirtung_id": z["id"], "art": art, "typ": typ, "original": f"{stamm}_original.{typ}",
             "dateiname": "".join(c for c in (dateiname or "") if c.isprintable())[-120:],
             "pruefsumme": hashlib.sha256(daten).hexdigest(), "hochgeladen": jetzt(), "seiten": 1,
             "ansicht": None, "aufbereitet": None, "ecken_json": None, "erkannt": 0}
    if typ == "pdf":
        werte["seiten"] = belegbild.pdf_seiten(daten)
        dateien = {werte["original"]: daten}
    else:
        bild = belegbild.laden(daten)
        ecken, erkannt = belegbild.ecken_erkennen(bild)
        werte.update(ansicht=f"{stamm}_ansicht.jpg", aufbereitet=f"{stamm}.jpg", ecken_json=json.dumps(ecken),
                     erkannt=1 if erkannt else 0)
        dateien = {werte["original"]: daten, werte["ansicht"]: belegbild.ansicht(bild),
                   werte["aufbereitet"]: belegbild.aufbereiten(bild, ecken)}
        if not erkannt:
            hinweise.append(f"Bei „{werte['dateiname'] or 'dem Foto'}“ hat PauschPilot die Ränder des Belegs nicht sicher "
                            "erkannt und das ganze Bild genommen. Prüf die Ecken mit „Ecken prüfen“.")
    # Erst jetzt sperren (die Bildaufbereitung oben dauert): Ist der Beleg inzwischen festgeschrieben oder gelöscht –
    # etwa in einem zweiten Fenster –, kommt keine Anlage mehr dazu.
    stand = schreibsperre(con).execute("SELECT status FROM bewirtungen WHERE id = ?", (z["id"],)).fetchone()
    if stand is None or stand["status"] != "entwurf":
        raise belegbild.BildFehler("Der Beleg ist inzwischen festgeschrieben oder gelöscht – die Anlage wurde nicht "
                                   "übernommen.")
    for name, inhalt in dateien.items():
        _schreiben(name, inhalt)
    spalten = list(werte)
    cur = con.execute(f"INSERT INTO bewirtung_dateien ({', '.join(spalten)}) VALUES ({', '.join('?' for _ in spalten)})",
                      [werte[s] for s in spalten])
    protokolliere("Anlage hinzugefügt", z["nr"], {k: werte[k] for k in ("art", "typ", "original", "dateiname",
                                                                       "pruefsumme", "seiten", "erkannt")})
    return anlage_laden(z["id"], cur.lastrowid), hinweise


def anlage_bearbeiten(z: dict, a: dict, ecken=None, drehung: int | None = None, farbe: bool | None = None,
                      automatisch: bool = False) -> bool:
    """Aufbereitete Fassung neu erzeugen. `automatisch`: Ecken neu erkennen. Liefert, ob die Ecken sicher sind
    (automatisch sicher erkannt oder von Hand gesetzt)."""
    pfad = anlage_pfad(a["original"])
    if a["typ"] == "pdf" or pfad is None:
        raise belegbild.BildFehler("Diese Anlage lässt sich nicht bearbeiten.")
    bild = belegbild.laden(pfad.read_bytes())
    erkannt = bool(a["erkannt"])
    if automatisch:
        ecken, erkannt = belegbild.ecken_erkennen(bild)
    elif ecken is None:
        ecken = json.loads(a["ecken_json"] or "null") or belegbild.GANZ
    else:
        erkannt = True  # von Hand gesetzt oder bestätigt
    drehung = a["drehung"] if drehung is None else drehung % 360
    farbe = bool(a["farbe"]) if farbe is None else farbe
    _schreiben(a["aufbereitet"], belegbild.aufbereiten(bild, ecken, drehung, farbe))
    ecken_json, farbe_wert = json.dumps(ecken), 1 if farbe else 0
    # Anderes Bild → der erkannte Text passt nicht mehr dazu (Lage der Wörter) und fällt weg
    text_json = a.get("text_json") if _stand(ecken_json, drehung, farbe_wert) == a["stand"] else None
    verbindung().execute("UPDATE bewirtung_dateien SET ecken_json = ?, erkannt = ?, drehung = ?, farbe = ?, text_json = ? "
                         "WHERE id = ?", (ecken_json, 1 if erkannt else 0, drehung, farbe_wert, text_json, a["id"]))
    protokolliere("Anlage bearbeitet", z["nr"], {"anlage": a["original"], "ecken": ecken, "drehung": drehung,
                                                 "farbe": farbe})
    return erkannt


def foto_vorschau(daten: bytes, ecken=None, drehung: int = 0) -> dict:
    """Aufbereitete Fassung eines noch nicht gespeicherten Fotos – genau so, wie sie beim Anhängen entsteht
    (anlage_hinzufuegen: Ränder erkennen, gerade ziehen, Schwarzweiß). Für „Angaben übernehmen“ vor dem Speichern.
    `ecken`/`drehung`: von Hand korrigiert (sonst erkennt der Server die Ränder selbst). Speichert nichts.
    Liefert {jpeg, stand, ecken, drehung, erkannt}; der Stand ist derselbe, den die Anlage nach dem Speichern
    bekommt (mit den korrigierten Ecken: vorab_uebernehmen). Wirft belegbild.BildFehler mit verständlichem Text."""
    if belegbild.art(daten) == "pdf":
        raise belegbild.BildFehler("Bei PDF-Rechnungen gibt es noch keine Texterkennung – trag die Angaben bitte von "
                                   "Hand ein.")
    bild = belegbild.laden(daten)
    drehung = drehung % 360 if drehung in (0, 90, 180, 270, -90) else 0
    if ecken is None:
        ecken, erkannt = belegbild.ecken_erkennen(bild)
    else:
        erkannt = True
    return {"jpeg": belegbild.aufbereiten(bild, ecken, drehung), "stand": _stand(json.dumps(ecken), drehung, 0),
            "ecken": ecken, "drehung": drehung, "erkannt": erkannt}


def vorab_texte(roh) -> list[dict]:
    """Vor dem Speichern erkannte Texte aus dem Formular (Feld „ocr_vorab“): [{pruefsumme, stand, zeilen, ecken,
    drehung}, …] – ecken/drehung nur, wenn die Ränder im Fenster von Hand korrigiert wurden; zeilen ist null, wenn
    nur die Ränder korrigiert sind. Unbrauchbares fällt still weg – der Text ist nur eine Eingabehilfe und lässt sich jederzeit neu erkennen."""
    try:
        daten = json.loads(roh or "[]")
    except (ValueError, RecursionError):
        return []
    if not isinstance(daten, list):
        return []
    return [e for e in daten[:MAX_ANLAGEN] if isinstance(e, dict) and isinstance(e.get("pruefsumme"), str)
            and isinstance(e.get("stand"), str) and (e.get("zeilen") is None or isinstance(e.get("zeilen"), list))]


def vorab_uebernehmen(z: dict, a: dict, eintraege: list[dict]) -> bool:
    """Was vor dem Speichern im Fenster „Angaben übernehmen“ zu einem Foto entstand, an die neue Anlage hängen:
    von Hand korrigierte Ränder (und Drehung) und den erkannten Text – nur für dieselbe Datei (Prüfsumme). Der Text
    nur, wenn er zur Fassung passt (Stand). Liefert, ob ein Text übernommen wurde."""
    for e in eintraege:
        if e["pruefsumme"] != a["pruefsumme"]:
            continue
        ecken = belegbild.ecken_pruefen(e.get("ecken"))
        drehung = e.get("drehung")
        drehung = drehung % 360 if isinstance(drehung, int) and not isinstance(drehung, bool) \
            and drehung % 90 == 0 else 0
        if ecken is not None or drehung:
            try:
                anlage_bearbeiten(z, a, ecken, drehung)
            except belegbild.BildFehler:  # unbrauchbare Ecken: Anlage behält die automatisch erkannten
                return False
            a = anlage_laden(z["id"], a["id"])
        if e["zeilen"] is None or e["stand"] != a["stand"]:  # nur Ränder korrigiert, Text (noch) nicht erkannt
            return False
        try:
            anlage_text_speichern(a, {"zeilen": e["zeilen"]}, e["stand"])
        except belegtext.TextFehler:
            return False
        return True
    return False


def anlage_ecken_erkennen(a: dict) -> tuple[list[list[float]], bool]:
    """Ränder einer Foto-Anlage automatisch erkennen, ohne etwas zu ändern (Fenster „Angaben übernehmen“)."""
    pfad = anlage_pfad(a["original"])
    if a["typ"] == "pdf" or pfad is None:
        raise belegbild.BildFehler("Diese Anlage lässt sich nicht bearbeiten.")
    return belegbild.ecken_erkennen(belegbild.laden(pfad.read_bytes()))


def anlage_text(a: dict) -> list[dict] | None:
    """Erkannter Text eines Fotos (Zeilen mit Wörtern), wenn er zur aktuellen Fassung passt."""
    return belegtext.gespeichert(a) if a["typ"] != "pdf" else None


def anlage_text_speichern(a: dict, roh, stand: str) -> list[dict]:
    """Vom Browser erkannten Text prüfen und bei der Anlage speichern. `stand`: Fassung, auf der erkannt wurde – passt
    sie nicht mehr (Ecken inzwischen geändert), wirft das belegtext.TextFehler. Liefert die gespeicherten Zeilen."""
    if a["typ"] == "pdf":
        raise belegtext.TextFehler("Bei PDF-Anlagen gibt es keine Texterkennung.")
    if stand != a["stand"]:
        raise belegtext.TextFehler("Das Foto wurde inzwischen geändert. Lade die Seite neu und öffne „Angaben übernehmen“ "
                                   "noch einmal.")
    zeilen = belegtext.aufbereiten(roh)
    verbindung().execute("UPDATE bewirtung_dateien SET text_json = ? WHERE id = ?",
                         (belegtext.speicherform(zeilen, a["stand"]), a["id"]))
    return zeilen


def anlage_entfernen(z: dict, a: dict) -> None:
    """Nur im Entwurf: Anlage samt Dateien löschen."""
    verbindung().execute("DELETE FROM bewirtung_dateien WHERE id = ?", (a["id"],))
    _entfernen(a["original"], a["ansicht"], a["aufbereitet"])
    protokolliere("Anlage entfernt", z["nr"], {"anlage": a["original"], "dateiname": a["dateiname"]})


def anlagen_entfernen(z: dict) -> None:
    for a in anlagen(z["id"]):
        anlage_entfernen(z, a)


def anlagen_kopieren(quelle: dict, ziel: dict) -> int:
    """Anlagen eines Belegs in eine Kopie übernehmen (gleiche Ecken, Drehung und Farbe)."""
    anzahl = 0
    for a in anlagen(quelle["id"]):
        pfad = anlage_pfad(a["original"])
        if pfad is None:
            continue
        neu, _ = anlage_hinzufuegen(ziel, pfad.read_bytes(), a["dateiname"], a["art"])
        if a["typ"] != "pdf":
            anlage_bearbeiten(ziel, neu, json.loads(a["ecken_json"] or "null") or belegbild.GANZ, a["drehung"],
                              bool(a["farbe"]))
            zeilen = anlage_text(a)
            kopie = anlage_laden(ziel["id"], neu["id"])
            if zeilen is not None and kopie["stand"] == a["stand"]:  # gleiche Fassung → erkannter Text passt auch
                verbindung().execute("UPDATE bewirtung_dateien SET text_json = ? WHERE id = ?",
                                     (belegtext.speicherform(zeilen, kopie["stand"]), kopie["id"]))
        anzahl += 1
    return anzahl
