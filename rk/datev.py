"""DATEV-Buchungsstapel im EXTF-Format (Version 700, Formatversion 13)."""
import unicodedata
from datetime import date, datetime

from .dienste import wj_beginn

SPALTEN = [
    "Umsatz (ohne Soll/Haben-Kz)", "Soll/Haben-Kennzeichen", "WKZ Umsatz", "Kurs", "Basis-Umsatz",
    "WKZ Basis-Umsatz", "Konto", "Gegenkonto (ohne BU-Schlüssel)", "BU-Schlüssel", "Belegdatum",
    "Belegfeld 1", "Belegfeld 2", "Skonto", "Buchungstext", "Postensperre", "Diverse Adressnummer",
    "Geschäftspartnerbank", "Sachverhalt", "Zinssperre", "Beleglink",
]
for _i in range(1, 9):
    SPALTEN += [f"Beleginfo - Art {_i}", f"Beleginfo - Inhalt {_i}"]
SPALTEN += [
    "KOST1 - Kostenstelle", "KOST2 - Kostenstelle", "Kost-Menge", "EU-Land u. UStID (Bestimmung)",
    "EU-Steuersatz (Bestimmung)", "Abw. Versteuerungsart", "Sachverhalt L+L", "Funktionsergänzung L+L",
    "BU 49 Hauptfunktionstyp", "BU 49 Hauptfunktionsnummer", "BU 49 Funktionsergänzung",
]
for _i in range(1, 21):
    SPALTEN += [f"Zusatzinformation - Art {_i}", f"Zusatzinformation- Inhalt {_i}"]
SPALTEN += [
    "Stück", "Gewicht", "Zahlweise", "Forderungsart", "Veranlagungsjahr", "Zugeordnete Fälligkeit",
    "Skontotyp", "Auftragsnummer", "Buchungstyp", "USt-Schlüssel (Anzahlungen)",
    "EU-Mitgliedstaat (Anzahlungen)", "Sachverhalt L+L (Anzahlungen)", "EU-Steuersatz (Anzahlungen)",
    "Erlöskonto (Anzahlungen)", "Herkunft-Kz", "Leerfeld", "KOST-Datum", "SEPA-Mandatsreferenz",
    "Skontosperre", "Gesellschaftername", "Beteiligtennummer", "Identifikationsnummer", "Zeichnernummer",
    "Postensperre bis", "Bezeichnung SoBil-Sachverhalt", "Kennzeichen SoBil-Buchung", "Festschreibung",
    "Leistungsdatum", "Datum Zuord. Steuerperiode", "Fälligkeit", "Generalumkehr (GU)", "Steuersatz",
    "Land", "Abrechnungsreferenz", "BVV-Position", "EU-Land u. UStID (Ursprung)",
    "EU-Steuersatz (Ursprung)", "Abw. Skontokonto",
]
assert len(SPALTEN) == 125, len(SPALTEN)

ERLAUBT_BELEGFELD = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789$&%*+-/")


def _q(text: str) -> str:
    return '"' + str(text).replace('"', '""') + '"'


def _betrag(cent: int) -> str:
    """Betrag ohne Vorzeichen-Fehler: -2050 Cent → „-20,50“ (nicht „-21,50“ wie mit // und %)."""
    vorzeichen = "-" if cent < 0 else ""
    cent = abs(cent)
    return f"{vorzeichen}{cent // 100},{cent % 100:02d}"


def _belegfeld(text: str) -> str:
    return "".join(c for c in text if c in ERLAUBT_BELEGFELD)[:36]


ZIFFERN = set("0123456789")


def _nur_ziffern(text, standard: str) -> str:
    """Nur die Ziffern 0–9 (str.isdigit ließe auch „²“ oder arabische Ziffern durch)."""
    z = "".join(c for c in str(text or "") if c in ZIFFERN)
    return z or standard


# Buchstaben, die cp1252 nicht kennt und die sich nicht in Grundbuchstabe + Akzent zerlegen lassen
_ERSATZ = {"Ł": "L", "ł": "l", "Đ": "D", "đ": "d", "Ħ": "H", "ħ": "h", "ı": "i", "Ŧ": "T", "ŧ": "t", "ĸ": "k",
           "Ŋ": "N", "ŋ": "n", "ſ": "s"}


def cp1252_text(text: str) -> str:
    """Text so umschreiben, dass er in cp1252 (DATEV) passt: „Łódź“ → „Lodz“ statt „?ód?“. Was cp1252 kennt
    (ä, ö, ü, ß, é …), bleibt unverändert."""
    aus = []
    for c in str(text):
        try:
            c.encode("cp1252")
            aus.append(c)
            continue
        except UnicodeEncodeError:
            pass
        if c in _ERSATZ:
            aus.append(_ERSATZ[c])
            continue
        zerlegt = "".join(z for z in unicodedata.normalize("NFKD", c) if not unicodedata.combining(z))
        try:
            zerlegt.encode("cp1252")
            aus.append(zerlegt)
        except UnicodeEncodeError:
            aus.append("?")
    return "".join(aus)


SACHKONTENLAENGEN = (4, 5, 6, 7, 8)  # so viele Stellen lässt DATEV für Sachkonten zu


def sachkontenlaenge(e: dict) -> int:
    """Sachkontenlänge aus den Einstellungen; ein ungültiger (älterer) Wert gilt als 4 statt die Seite abstürzen zu lassen."""
    try:
        laenge = int(str(e.get("sachkontenlaenge") or 4).strip())
    except ValueError:
        return 4
    return laenge if laenge in SACHKONTENLAENGEN else 4


def sperrgruende(e: dict, von: date, bis: date) -> list[str]:
    """Gründe, aus denen keine Abrechnung erstellt werden darf – der Buchungsstapel wäre ungültig."""
    if von > bis:
        return ["Der Zeitraum endet vor seinem Beginn."]
    if wj_beginn(von, e) != wj_beginn(bis, e):
        return ["Der Zeitraum liegt in zwei Wirtschaftsjahren. Bitte je Wirtschaftsjahr getrennt abrechnen."]
    return []


def pruefe(e: dict, von: date, bis: date, konten: dict | None = None, posten: list[dict] | None = None) -> list[str]:
    """Hinweise, die den Import beim Steuerberater verhindern würden (einschließlich der Sperrgründe)."""
    probleme = sperrgruende(e, von, bis)
    if not _nur_ziffern(e.get("datev_berater"), ""):
        probleme.append("Beraternummer fehlt (Systemeinstellungen → DATEV). Bitte beim Steuerberater erfragen.")
    if not _nur_ziffern(e.get("datev_mandant"), ""):
        probleme.append("Mandantennummer fehlt (Systemeinstellungen → DATEV). Bitte beim Steuerberater erfragen.")
    laenge = sachkontenlaenge(e)
    felder = [("konto_vma", "Konto Verpflegung"), ("konto_fahrt", "Konto Fahrtkosten"), ("gegenkonto", "Gegenkonto")]
    if any(p.get("art") == "uebernachtung" for p in posten or []):
        felder.append(("konto_uebernachtung", "Konto Übernachtung"))
    for feld, name in felder:
        wert = (konten or e).get(feld)
        if len(_nur_ziffern(wert, "")) != laenge:
            probleme.append(f"{name} („{wert or '–'}“) hat nicht {laenge} Stellen.")
    return probleme


def erzeuge(posten: list[dict], e: dict, von: date, bis: date, bezeichnung: str, storno: bool = False) -> bytes:
    """Buchungsstapel; mit storno=True als Generalumkehr der Originalbuchungen."""
    jetzt = datetime.now()
    zeitstempel = jetzt.strftime("%Y%m%d%H%M%S") + f"{jetzt.microsecond // 1000:03d}"
    kopf = [
        _q("EXTF"), "700", "21", _q("Buchungsstapel"), "13", zeitstempel, "", _q("RE"), _q(""), _q(""),
        # Fehlen Berater- oder Mandantennummer, bleibt das Feld leer – keine Ersatznummer, die beim Einlesen
        # stillschweigend im falschen Mandanten landen könnte (die Abrechnungsseite weist darauf hin)
        _nur_ziffern(e.get("datev_berater"), ""),
        _nur_ziffern(e.get("datev_mandant"), ""),
        wj_beginn(von, e).strftime("%Y%m%d"),
        str(sachkontenlaenge(e)),
        von.strftime("%Y%m%d"),
        bis.strftime("%Y%m%d"),
        _q(bezeichnung[:30]),
        _q((e.get("diktatkuerzel") or "RK")[:2]),
        "1", "0", "0", _q("EUR"), "", _q(""), "", "", _q(e.get("skr") or "03"), "", "", _q(""), _q(""),
    ]
    zeilen = [";".join(kopf), ";".join(SPALTEN)]
    for p in posten:
        z = [""] * len(SPALTEN)
        # DATEV erwartet den Umsatz ohne Vorzeichen; ein negativer Betrag wird zur Haben-Buchung
        z[0] = _betrag(abs(p["betrag"]))
        z[1] = _q("H" if p["betrag"] < 0 else "S")
        z[2] = _q("EUR")
        z[6] = _nur_ziffern(p["konto"], "")
        z[7] = _nur_ziffern(p["gegenkonto"], "")
        z[9] = p["datum"].strftime("%d%m")
        z[10] = _q(_belegfeld(p["beleg"]))
        z[13] = _q(" ".join((("Storno " if storno else "") + p["text"]).split())[:60])
        if storno:
            z[SPALTEN.index("Generalumkehr (GU)")] = "1"
        zeilen.append(";".join(z))
    return cp1252_text("\r\n".join(zeilen) + "\r\n").encode("cp1252", errors="replace")
