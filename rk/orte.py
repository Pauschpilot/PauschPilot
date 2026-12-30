"""Ortsverzeichnis: passt das Land zum Reiseziel?

PauschPilot kennt alle Orte ab 5.000 Einwohnern weltweit, mit deutschen und anderen Schreibweisen (Auszug aus
GeoNames, Lizenz CC BY 4.0; Datei rk/daten/orte.csv.gz, erzeugt mit werkzeuge/orte_erzeugen.py). Gibt jemand
im Reiseformular ein Reiseziel ein, prüft `pruefen`, ob das gewählte Land dazu passt:

* passt       – das Land passt (oder den Ort kennt PauschPilot auch im gewählten Land)
* eindeutig   – ein anderes Land kommt in Frage; das Formular stellt es ein und sagt Bescheid
* mehrdeutig  – mehrere Länder kommen in Frage (Valencia: Spanien oder Venezuela); das Formular fragt nach
* unbekannt   – den Ort kennt PauschPilot nicht; dann passiert nichts

Zuerst zählt das Land der letzten Reise an denselben Ort, aber nur, wenn das Verzeichnis nicht widerspricht – so
setzt sich ein früherer Tippfehler („Wien“ mit „Deutschland“) nicht fort. Städte mit eigenem Satz (Mailand, Paris
samt Umland, Kanarische Inseln, New York City …) werden erkannt. Es bleibt ein Hinweis: Gerechnet wird immer mit
dem Land, das im Formular steht.
"""
import gzip
import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .berechnung import ERSATZLAND, INLAND, UEBRIGEN, namen_des_landes

DATEI = Path(__file__).parent / "daten" / "orte.csv.gz"
EINDEUTIG_FAKTOR = 8  # So viel größer muss der größte Ort sein als der nächste in einem anderen Land
ZWERG_FAKTOR = 100  # Orte, die so viel kleiner sind als der größte gleichen Namens, zählen nicht (Peking bei Fürth)

# Ländercode (ISO 3166) → Name in der neuesten BMF-Tabelle (bzw. in berechnung.ZUORDNUNG). Heißt ein Land in der
# Tabelle eines früheren Jahres anders (berechnung.UMBENANNT), findet `_Laender.name` es trotzdem.
LAENDER = {
    "AD": "Andorra", "AE": "Vereinigte Arabische Emirate", "AG": "Antigua und Barbuda", "AL": "Albanien",
    "AM": "Armenien", "AO": "Angola", "AR": "Argentinien", "AT": "Österreich", "AU": "Australien",
    "AZ": "Aserbaidschan", "BA": "Bosnien und Herzegowina", "BB": "Barbados", "BD": "Bangladesch", "BE": "Belgien",
    "BF": "Burkina Faso", "BG": "Bulgarien", "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin", "BN": "Brunei",
    "BO": "Bolivien", "BR": "Brasilien", "BT": "Bhutan", "BW": "Botsuana", "BY": "Belarus", "CA": "Kanada",
    "CD": "Kongo, Demokratische Republik", "CF": "Zentralafrikanische Republik", "CG": "Kongo, Republik",
    "CH": "Schweiz", "CI": "Côte d'Ivoire", "CL": "Chile", "CM": "Kamerun", "CN": "China", "CO": "Kolumbien",
    "CR": "Costa Rica", "CU": "Kuba", "CV": "Kap Verde", "CY": "Zypern", "CZ": "Tschechien",
    "DE": INLAND, "DJ": "Dschibuti", "DK": "Dänemark", "DM": "Dominica", "DO": "Dominikanische Republik",
    "DZ": "Algerien", "EC": "Ecuador", "EE": "Estland", "EG": "Ägypten", "ER": "Eritrea", "ES": "Spanien",
    "ET": "Äthiopien", "FI": "Finnland", "FJ": "Fidschi", "FM": "Mikronesien", "FR": "Frankreich", "GA": "Gabun",
    "GB": "Vereinigtes Königreich", "GD": "Grenada", "GE": "Georgien", "GH": "Ghana", "GM": "Gambia",
    "GN": "Guinea", "GQ": "Äquatorialguinea", "GR": "Griechenland", "GT": "Guatemala", "GW": "Guinea-Bissau",
    "GY": "Guyana", "HK": "China", "HN": "Honduras", "HR": "Kroatien", "HU": "Ungarn", "ID": "Indonesien",
    "IE": "Irland", "IL": "Israel", "IN": "Indien", "IR": "Iran", "IS": "Island", "IT": "Italien", "JM": "Jamaika",
    "JO": "Jordanien", "JP": "Japan", "KE": "Kenia", "KG": "Kirgisistan", "KH": "Kambodscha",
    "KN": "St. Kitts und Nevis", "KR": "Korea, Republik", "KW": "Kuwait", "KZ": "Kasachstan", "LA": "Laos",
    "LB": "Libanon", "LC": "St. Lucia", "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia", "LS": "Lesotho",
    "LT": "Litauen", "LU": "Luxemburg", "LV": "Lettland", "MA": "Marokko", "MC": "Monaco",
    "MD": "Moldau, Republik", "ME": "Montenegro", "MG": "Madagaskar", "MH": "Marshall Inseln",
    "MK": "Nordmazedonien", "ML": "Mali", "MM": "Myanmar", "MN": "Mongolei", "MR": "Mauretanien", "MT": "Malta",
    "MU": "Mauritius", "MV": "Malediven", "MW": "Malawi", "MX": "Mexiko", "MY": "Malaysia", "MZ": "Mosambik",
    "NA": "Namibia", "NE": "Niger", "NG": "Nigeria", "NI": "Nicaragua", "NL": "Niederlande", "NO": "Norwegen",
    "NP": "Nepal", "NZ": "Neuseeland", "OM": "Oman", "PA": "Panama", "PE": "Peru", "PG": "Papua-Neuguinea",
    "PH": "Philippinen", "PK": "Pakistan", "PL": "Polen", "PT": "Portugal", "PW": "Palau", "PY": "Paraguay",
    "QA": "Katar", "RO": "Rumänien", "RS": "Serbien", "RU": "Russische Föderation", "RW": "Ruanda",
    "SA": "Saudi-Arabien", "SE": "Schweden", "SG": "Singapur", "SI": "Slowenien", "SK": "Slowakei",
    "SL": "Sierra Leone", "SM": "San Marino", "SN": "Senegal", "SR": "Suriname", "SS": "Südsudan",
    "ST": "São Tomé – Príncipe", "SV": "El Salvador", "TD": "Tschad", "TG": "Togo", "TH": "Thailand",
    "TJ": "Tadschikistan", "TM": "Turkmenistan", "TN": "Tunesien", "TO": "Tonga", "TR": "Türkei",
    "TT": "Trinidad und Tobago", "TW": "Taiwan", "TZ": "Tansania", "UA": "Ukraine", "UG": "Uganda", "US": "USA",
    "UY": "Uruguay", "UZ": "Usbekistan", "VA": "Vatikanstaat", "VC": "St. Vincent und die Grenadinen",
    "VE": "Venezuela", "VN": "Vietnam", "WS": "Samoa", "XK": "Kosovo", "ZA": "Südafrika", "ZM": "Sambia",
    "ZW": "Simbabwe",
}

# Staaten ohne eigenen Satz in der BMF-Tabelle: Es gilt der Satz für Luxemburg
OHNE_SATZ = {
    "AF": "Afghanistan", "BS": "Bahamas", "BZ": "Belize", "HT": "Haiti", "IQ": "Irak", "KI": "Kiribati",
    "KM": "Komoren", "KP": "Nordkorea", "LY": "Libyen", "NR": "Nauru", "PS": "Palästinensische Gebiete",
    "SB": "Salomonen", "SC": "Seychellen", "SD": "Sudan", "SO": "Somalia", "SY": "Syrien", "SZ": "Eswatini",
    "TL": "Timor-Leste", "TV": "Tuvalu", "VU": "Vanuatu", "YE": "Jemen",
}

# Übersee- und Außengebiete: Es gilt der Satz des Mutterlands
GEBIETE = {
    "AI": "GB", "AS": "US", "AW": "NL", "AX": "FI", "BL": "FR", "BM": "GB", "BQ": "NL", "CC": "AU", "CK": "NZ",
    "CW": "NL", "CX": "AU", "FK": "GB", "FO": "DK", "GF": "FR", "GG": "GB", "GI": "GB", "GL": "DK", "GP": "FR",
    "GS": "GB", "GU": "US", "IM": "GB", "JE": "GB", "KY": "GB", "MF": "FR", "MO": "CN", "MP": "US", "MQ": "FR",
    "MS": "GB", "NC": "FR", "NF": "AU", "NU": "NZ", "PF": "FR", "PM": "FR", "PN": "GB", "PR": "US", "RE": "FR",
    "SH": "GB", "SJ": "NO", "SX": "NL", "TC": "GB", "TF": "FR", "TK": "NZ", "VG": "GB", "VI": "US", "WF": "FR",
    "YT": "FR",
}

# Städte mit eigenem Satz, die mehr umfassen als den Ort gleichen Namens
# (Anfang des vereinfachten Ortsnamens in der BMF-Tabelle, Ländercode, Prüfung des eingegebenen Orts)
SONDERFAELLE = [
    ("paris sowie departements", "FR", lambda o: o.region == "11"),  # Region Île-de-France: 75, 77, 78, 91–95
    ("kanarische inseln", "ES", lambda o: o.region == "53"),
    ("hongkong", "HK", lambda o: True),
    ("washington d c", "US", lambda o: o.region == "DC"),
]
# Weitere Namen für Orte, die zu einer Stadt mit eigenem Satz gehören (Stadtteile, die GeoNames einzeln führt)
ZUSATZNAMEN = {
    "new york city": ["new york", "manhattan", "brooklyn", "queens", "the bronx", "bronx", "staten island"],
}

_ERSATZ = str.maketrans({"ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d", "ł": "l", "ı": "i", "þ": "th",
                         "ð": "d", "ŀ": "l"})
_TRENNER = re.compile(r"\s*(?:[,;/(\[]| - | – )\s*")
# Wörter, die allein nie als Ort gelten („Airport Hamburg“ ist Hamburg, nicht der Ort Airport in Hawaii)
_KEIN_ORT = {"airport", "flughafen", "center", "centre", "zentrum", "city", "mitte", "messe", "hafen", "werk",
             "bahnhof", "hbf", "hotel", "nord", "sud", "ost", "west", "stadt", "innenstadt", "altstadt", "kunde"}


def vereinfachen(text: str) -> str:
    """Suchform eines Namens: klein, ohne Akzente, nur Buchstaben und Ziffern („Zürich“ → „zurich“)."""
    t = (text or "").lower().translate(_ERSATZ)
    t = "".join(z for z in unicodedata.normalize("NFKD", t) if not unicodedata.combining(z))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


@dataclass(frozen=True)
class Ort:
    """Ein Ort; Land, Einwohnerzahl und Region zusammen kennzeichnen ihn eindeutig genug, um eine Stadt mit eigenem
    Satz wiederzuerkennen (die Datei kommt so ohne Ortsnummern aus und bleibt klein)."""
    land: str  # Ländercode
    einwohner: int  # in Tausend
    region: str  # Region (bei GeoNames „admin1“), z. B. „11“ für Île-de-France


_tabelle: dict[str, str] | None = None
_sperre = threading.Lock()


def _laden() -> dict[str, str]:
    """Verzeichnis beim ersten Gebrauch laden (etwa 0,7 s, rund 40 MB Arbeitsspeicher). Fehlt die Datei, bleibt es
    leer – dann gibt es eben keine Vorschläge."""
    global _tabelle
    if _tabelle is None:
        with _sperre:
            if _tabelle is None:
                tabelle = {}
                try:
                    text = gzip.decompress(DATEI.read_bytes()).decode("utf-8")
                except (OSError, EOFError, UnicodeDecodeError):
                    text = ""
                for zeile in text.splitlines():
                    if zeile and not zeile.startswith("#"):
                        name, _, rest = zeile.partition(";")
                        tabelle[name] = rest
                _tabelle = tabelle
    return _tabelle


def orte(name: str) -> list[Ort]:
    """Alle Orte mit diesem (vereinfachten) Namen, je Land der größte, größter zuerst."""
    roh = _laden().get(name)
    if not roh:
        return []
    liste = []
    for teil in roh.split("|"):
        land, einwohner, region = (teil.split(":") + ["", ""])[:3]
        liste.append(Ort(land, int(einwohner or 0), region))
    return liste


def _suchbegriffe(text: str) -> list[str]:
    """„Wien, Kunde Muster“ → wien kunde muster, wien, …: erst der ganze Text, dann der Teil vor einem Komma oder
    einer Klammer, dann ohne Wörter am Ende (Hamburg Hafen → Hamburg) oder am Anfang (Messe München → München)."""
    begriffe: list[str] = []

    def dazu(t: str, mindestens: int = 2):
        if len(t) >= mindestens and t not in begriffe and t not in _KEIN_ORT:
            begriffe.append(t)

    dazu(vereinfachen(text))
    dazu(vereinfachen(_TRENNER.split(text.strip(), 1)[0]))
    for ganz in list(begriffe):
        woerter = ganz.split()
        for n in range(len(woerter) - 1, 0, -1):
            dazu(" ".join(woerter[:n]), 4)
        for n in range(1, len(woerter)):
            dazu(" ".join(woerter[n:]), 4)
    return begriffe


def suche(text: str) -> list[Ort]:
    """Orte zum eingegebenen Reiseziel (erster Suchbegriff, der etwas findet)."""
    for begriff in _suchbegriffe(text or ""):
        gefunden = orte(begriff)
        if gefunden:
            return gefunden
    return []


def aufbau(pauschalen, jahr: int | None = None) -> dict[str, tuple[str, str]]:
    """Einträge der Länderauswahl → (Land, Ort) – wie im Formular aus der Tabelle des Jahres, in dem die Reise
    beginnt (ohne Jahr: der neuesten), siehe `Pauschalen.auswahl_jahr`."""
    tab_jahr = pauschalen.auswahl_jahr(jahr)
    schluessel = pauschalen.laender(tab_jahr)
    zeilen = pauschalen.tabelle.get(tab_jahr, {})
    out = {}
    for s in schluessel:
        z = zeilen.get(s)
        out[s] = ((z.get("land") or s).strip(), (z.get("ort") or "").strip()) if z else (s, "")
    return out


def in_auswahl(schluessel: str | None, pauschalen, auswahl: dict[str, tuple[str, str]]) -> str | None:
    """Land einer früheren Reise als Eintrag der Auswahl. Steht der alte Eintrag nicht darin (z. B. eine Stadt, die
    das BMF in diesem Jahr nicht eigens führt, oder ein Land, das dort anders heißt), gilt der Eintrag für das
    ganze Land bzw. „im Übrigen“ desselben Landes."""
    if not schluessel or schluessel in auswahl:
        return schluessel or None
    if not any(schluessel in zeilen for zeilen in pauschalen.tabelle.values()):
        return None
    namen = namen_des_landes(pauschalen.land_ort(schluessel)[0])
    return next((s for s, (l, o) in auswahl.items() if l in namen and not _ist_stadtzeile(o)), None)


def _ist_stadtzeile(ort: str) -> bool:
    return bool(ort) and ort != UEBRIGEN


def _gehoert_zu_zeile(o: Ort, zeilen_ort: str) -> bool:
    """Gilt für den Ort o der Satz der Stadt aus der BMF-Tabelle?"""
    name = vereinfachen(zeilen_ort)
    for anfang, land, pruefung in SONDERFAELLE:
        if name.startswith(anfang):
            return o.land == land and pruefung(o)
    for n in [name] + ZUSATZNAMEN.get(name, []):
        if o in orte(n):
            return True
    return False


class _Laender:
    """Länderauswahl, nach Ländern geordnet: Land → Städte mit eigenem Satz und Eintrag „im Übrigen“."""

    def __init__(self, auswahl: dict[str, tuple[str, str]]):
        self.auswahl = auswahl
        self.staedte: dict[str, list[tuple[str, str]]] = {}
        self.uebrige: dict[str, str] = {}
        for schluessel, (land, ort) in auswahl.items():
            if _ist_stadtzeile(ort):
                self.staedte.setdefault(land, []).append((schluessel, ort))
            else:
                self.uebrige.setdefault(land, schluessel)

    def land(self, schluessel: str) -> str:
        return self.auswahl.get(schluessel, (schluessel, ""))[0]

    def name(self, land: str) -> str | None:
        """Unter welchem Namen steht das Land in dieser Auswahl? (Das BMF hat einzelne Länder umbenannt.)"""
        return next((n for n in namen_des_landes(land) if n in self.uebrige or n in self.staedte), None)

    def ist_stadt(self, schluessel: str) -> bool:
        return _ist_stadtzeile(self.auswahl.get(schluessel, ("", ""))[1])

    def schluessel(self, land: str, o: Ort) -> str | None:
        """Eintrag der Auswahl für den Ort o im Land: die passende Stadt oder „im Übrigen“."""
        for schluessel, ort in self.staedte.get(land, []):
            if _gehoert_zu_zeile(o, ort):
                return schluessel
        return self.uebrige.get(land)


def _kandidaten(gefunden: list[Ort], laender: _Laender) -> list[dict]:
    """Gefundene Orte → mögliche Einträge der Länderauswahl, größter Ort zuerst."""
    je_eintrag: dict[str, dict] = {}
    for o in gefunden:
        zusatz = ""
        if o.land in LAENDER:
            land = LAENDER[o.land]
        elif o.land in GEBIETE:
            land = LAENDER[GEBIETE[o.land]]
            zusatz = f"gehört zu „{land}“, dort gilt der Satz des Mutterlands"
        elif o.land in OHNE_SATZ:
            land = OHNE_SATZ[o.land]
        else:
            continue
        if laender.name(land):
            land = laender.name(land)
        else:
            # Land ohne eigenen Satz in der Tabelle (auch: in diesem Jahr nicht mehr aufgeführt)
            if ERSATZLAND not in laender.uebrige:
                continue
            zusatz = f"{land} steht nicht in der BMF-Tabelle, dafür gilt der Satz für {ERSATZLAND}"
            land = ERSATZLAND
        schluessel = laender.schluessel(land, o)
        if not schluessel:
            continue
        bisher = je_eintrag.get(schluessel)
        if bisher is None or o.einwohner > bisher["einwohner"]:
            je_eintrag[schluessel] = {"schluessel": schluessel, "land": land, "einwohner": o.einwohner,
                                      "zusatz": zusatz}
    return sorted(je_eintrag.values(), key=lambda k: -k["einwohner"])


def _ergebnis(status: str, ort: str, land: str | None = None, auswahl=(), zusatz: str = "") -> dict:
    return {"status": status, "ort": ort, "land": land, "auswahl": list(auswahl),
            "zusatz": f" ({zusatz})" if zusatz else ""}


def pruefen(ort: str, land: str, auswahl: dict[str, tuple[str, str]], frueher: str | None = None) -> dict:
    """Passt das gewählte Land zum Reiseziel? Ergebnis siehe Kopf dieser Datei.

    ort: Reiseziel wie eingegeben; land: gewählter Eintrag der Länderauswahl; auswahl: siehe `aufbau`;
    frueher: Eintrag der Länderauswahl bei der letzten Reise an denselben Ort (oder None)."""
    ort = (ort or "").strip()
    if not ort:
        return _ergebnis("unbekannt", ort)
    laender = _Laender(auswahl)
    kandidaten = _kandidaten(suche(ort), laender)
    if kandidaten:
        # Winzige Namensvettern (oft nur ein alter Zweitname) übersehen
        kandidaten = [k for k in kandidaten if k["einwohner"] * ZWERG_FAKTOR >= kandidaten[0]["einwohner"]]
    zuletzt = "wie bei der letzten Reise dorthin"

    if not kandidaten:
        # Unbekannter Ort: Nur wenn noch „Deutschland“ steht, hilft die letzte Reise dorthin (sonst würde ein
        # früherer Fehler eine bewusste Wahl überschreiben)
        if frueher and frueher in auswahl and land == INLAND and frueher != INLAND:
            return _ergebnis("eindeutig", ort, frueher, [frueher], zuletzt)
        return _ergebnis("unbekannt", ort)

    eintraege = {k["schluessel"]: k for k in kandidaten}
    if land in eintraege:
        return _ergebnis("passt", ort, land, [land])

    # Ort gibt es auch im gewählten Land: höchstens den Eintrag innerhalb des Landes richtigstellen
    im_land = next((k for k in kandidaten if k["land"] == laender.land(land)), None)
    if im_land:
        if laender.ist_stadt(land) and not laender.ist_stadt(im_land["schluessel"]):
            # Gewählt ist eine Stadt mit eigenem Satz, der Ort heißt anders (z. B. ein Stadtteil): so lassen
            return _ergebnis("passt", ort, land, [land])
        return _ergebnis("eindeutig", ort, im_land["schluessel"], [im_land["schluessel"]], im_land["zusatz"])

    # Letzte Reise an denselben Ort – zählt nur, wenn das Verzeichnis den Ort in diesem Land auch kennt
    if frueher:
        k = next((k for k in kandidaten if k["land"] == laender.land(frueher)), None)
        if k:
            return _ergebnis("eindeutig", ort, k["schluessel"], [k["schluessel"]], k["zusatz"] or zuletzt)

    erster = kandidaten[0]
    if len(kandidaten) == 1 or erster["einwohner"] >= EINDEUTIG_FAKTOR * max(kandidaten[1]["einwohner"], 1):
        return _ergebnis("eindeutig", ort, erster["schluessel"], [erster["schluessel"]], erster["zusatz"])
    return _ergebnis("mehrdeutig", ort, None, [k["schluessel"] for k in kandidaten[:4]])
