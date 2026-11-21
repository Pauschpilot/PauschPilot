"""DATEV-Buchungsstapel im EXTF-Format (Version 700, Formatversion 13)."""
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
    return f"{cent // 100},{cent % 100:02d}"


def _belegfeld(text: str) -> str:
    return "".join(c for c in text if c in ERLAUBT_BELEGFELD)[:36]


def _nur_ziffern(text, standard: str) -> str:
    z = "".join(c for c in str(text or "") if c.isdigit())
    return z or standard


def pruefe(e: dict, von: date, bis: date, konten: dict | None = None) -> list[str]:
    """Hinweise, die den Import beim Steuerberater verhindern würden."""
    probleme = []
    if not _nur_ziffern(e.get("datev_berater"), ""):
        probleme.append("Beraternummer fehlt (Systemeinstellungen → DATEV). Bitte beim Steuerberater erfragen.")
    if not _nur_ziffern(e.get("datev_mandant"), ""):
        probleme.append("Mandantennummer fehlt (Systemeinstellungen → DATEV). Bitte beim Steuerberater erfragen.")
    if wj_beginn(von, e) != wj_beginn(bis, e):
        probleme.append("Der Zeitraum liegt in zwei Wirtschaftsjahren. Bitte je Wirtschaftsjahr getrennt abrechnen.")
    laenge = int(e.get("sachkontenlaenge") or 4)
    for feld, name in (("konto_vma", "Konto Verpflegung"), ("konto_fahrt", "Konto Fahrtkosten"),
                       ("gegenkonto", "Gegenkonto")):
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
        _nur_ziffern(e.get("datev_berater"), "1001"),
        _nur_ziffern(e.get("datev_mandant"), "1"),
        wj_beginn(von, e).strftime("%Y%m%d"),
        str(int(e.get("sachkontenlaenge") or 4)),
        von.strftime("%Y%m%d"),
        bis.strftime("%Y%m%d"),
        _q(bezeichnung[:30]),
        _q((e.get("diktatkuerzel") or "RK")[:2]),
        "1", "0", "0", _q("EUR"), "", _q(""), "", "", _q(e.get("skr") or "03"), "", "", _q(""), _q(""),
    ]
    zeilen = [";".join(kopf), ";".join(SPALTEN)]
    for p in posten:
        z = [""] * len(SPALTEN)
        z[0] = _betrag(p["betrag"])
        z[1] = _q("S")
        z[2] = _q("EUR")
        z[6] = _nur_ziffern(p["konto"], "")
        z[7] = _nur_ziffern(p["gegenkonto"], "")
        z[9] = p["datum"].strftime("%d%m")
        z[10] = _q(_belegfeld(p["beleg"]))
        z[13] = _q(" ".join((("Storno " if storno else "") + p["text"]).split())[:60])
        if storno:
            z[SPALTEN.index("Generalumkehr (GU)")] = "1"
        zeilen.append(";".join(z))
    return ("\r\n".join(zeilen) + "\r\n").encode("cp1252", errors="replace")
