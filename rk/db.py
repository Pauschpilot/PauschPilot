import csv
import io
import json
import math
import os
import re
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS einstellungen (
    schluessel TEXT PRIMARY KEY,
    wert TEXT
);
CREATE TABLE IF NOT EXISTS pauschalen (
    jahr INTEGER NOT NULL,
    land TEXT NOT NULL,
    ort TEXT NOT NULL DEFAULT '',
    voll REAL NOT NULL,
    teil REAL NOT NULL,
    nacht REAL NOT NULL DEFAULT 0,
    hinweis TEXT NOT NULL DEFAULT '',
    sortierung INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (jahr, land, ort)
);
CREATE TABLE IF NOT EXISTS reisen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nr TEXT UNIQUE,
    beginn TEXT NOT NULL,
    ende TEXT NOT NULL,
    ziel TEXT NOT NULL,
    land TEXT NOT NULL,
    anlass TEXT NOT NULL,
    kunde TEXT NOT NULL DEFAULT '',
    ohne_uebernachtung INTEGER NOT NULL DEFAULT 0,
    fruehstueck_inkl INTEGER NOT NULL DEFAULT 0,
    laender_tageweise INTEGER NOT NULL DEFAULT 0,
    km REAL NOT NULL DEFAULT 0,
    naechte_pauschal INTEGER NOT NULL DEFAULT 0,
    notiz TEXT NOT NULL DEFAULT '',
    tage_json TEXT NOT NULL DEFAULT '{}',
    ergebnis_json TEXT,
    abrechnung_id INTEGER,
    erstellt TEXT,
    geaendert TEXT
);
CREATE TABLE IF NOT EXISTS abrechnungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nr TEXT UNIQUE,
    von TEXT NOT NULL,
    bis TEXT NOT NULL,
    erstellt TEXT NOT NULL,
    summe INTEGER NOT NULL DEFAULT 0,
    anzahl INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'aktiv',
    storniert TEXT,
    pdf TEXT,
    csv TEXT
);
CREATE TABLE IF NOT EXISTS reise_abrechnung (
    reise_id INTEGER NOT NULL,
    abrechnung_id INTEGER NOT NULL,
    PRIMARY KEY (reise_id, abrechnung_id)
);
CREATE TABLE IF NOT EXISTS protokoll (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL,
    aktion TEXT NOT NULL,
    objekt TEXT,
    details TEXT
);
CREATE TABLE IF NOT EXISTS nutzer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    benutzername TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL DEFAULT '',
    rolle TEXT NOT NULL DEFAULT 'nutzer',
    passwort_hash TEXT,
    passwort_version INTEGER NOT NULL DEFAULT 1,
    muss_aendern INTEGER NOT NULL DEFAULT 1,
    aktiv INTEGER NOT NULL DEFAULT 1,
    steuersatz TEXT NOT NULL DEFAULT '40',
    erstellt TEXT,
    letzte_anmeldung TEXT
);
CREATE TABLE IF NOT EXISTS unterschriften (
    nutzer_id INTEGER PRIMARY KEY,
    bild BLOB NOT NULL,
    hochgeladen TEXT NOT NULL
);
-- Laufende Anmeldungen: nur die Prüfsumme des Kennzeichens aus dem Anmelde-Cookie, siehe sitzung.py
CREATE TABLE IF NOT EXISTS sitzungen (
    kennung TEXT PRIMARY KEY,
    nutzer_id INTEGER NOT NULL,
    erstellt TEXT NOT NULL,
    zuletzt TEXT NOT NULL
);
-- Bewirtungsbelege (ab 1.18): Eigenbeleg über eine geschäftliche Bewirtung (§ 4 Abs. 5 Satz 1 Nr. 2 EStG).
-- Beträge in Cent der Rechnungswährung; betrag_eur nur bei fremder Währung (in Euro bezahlt bzw. umgerechnet).
CREATE TABLE IF NOT EXISTS bewirtungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nr TEXT UNIQUE,
    nutzer_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'entwurf',
    tag TEXT NOT NULL,
    lokal TEXT NOT NULL DEFAULT '',
    anschrift TEXT NOT NULL DEFAULT '',
    land TEXT NOT NULL DEFAULT 'Deutschland',
    anlass TEXT NOT NULL DEFAULT '',
    teilnehmer_json TEXT NOT NULL DEFAULT '[]',
    selbst_dabei INTEGER NOT NULL DEFAULT 1,
    waehrung TEXT NOT NULL DEFAULT 'EUR',
    betrag INTEGER NOT NULL DEFAULT 0,
    trinkgeld INTEGER NOT NULL DEFAULT 0,
    betrag_eur INTEGER,
    trinkgeld_nachweis TEXT NOT NULL DEFAULT '',
    zahlart TEXT NOT NULL DEFAULT 'firma',
    rechnung_nr TEXT NOT NULL DEFAULT '',
    handschriftlich INTEGER NOT NULL DEFAULT 0,
    begruendung TEXT NOT NULL DEFAULT '',
    notiz TEXT NOT NULL DEFAULT '',
    kopie_von INTEGER,
    erstellt TEXT,
    geaendert TEXT,
    festgeschrieben_am TEXT,
    freigegeben_am TEXT,
    freigegeben_von TEXT,
    erstattet_am TEXT,
    storniert_am TEXT,
    storniert_von TEXT,
    storno_grund TEXT,
    unterschrift_json TEXT,
    pdf TEXT,
    pdf_storno TEXT,
    pdf_pruefsumme TEXT
);
-- Anlagen zu Bewirtungsbelegen (ab 1.18): Foto oder PDF der Rechnung, Kartenbeleg, Quittung. Das Original bleibt
-- unverändert; bei Fotos gibt es dazu eine Ansicht (zum Ecken-Ziehen) und die aufbereitete Fassung für das PDF.
-- Ecken relativ (0 bis 1) im Uhrzeigersinn ab oben links, Drehung im Uhrzeigersinn in Grad.
CREATE TABLE IF NOT EXISTS bewirtung_dateien (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bewirtung_id INTEGER NOT NULL,
    art TEXT NOT NULL DEFAULT 'rechnung',
    typ TEXT NOT NULL,
    original TEXT NOT NULL,
    dateiname TEXT NOT NULL DEFAULT '',
    ansicht TEXT,
    aufbereitet TEXT,
    ecken_json TEXT,
    erkannt INTEGER NOT NULL DEFAULT 0,
    drehung INTEGER NOT NULL DEFAULT 0,
    farbe INTEGER NOT NULL DEFAULT 0,
    seiten INTEGER NOT NULL DEFAULT 1,
    pruefsumme TEXT NOT NULL,
    hochgeladen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reisen_ende ON reisen(ende);
CREATE INDEX IF NOT EXISTS idx_sitzungen_nutzer ON sitzungen(nutzer_id);
CREATE INDEX IF NOT EXISTS idx_bewirtungen_nutzer ON bewirtungen(nutzer_id);
CREATE INDEX IF NOT EXISTS idx_bewirtung_dateien ON bewirtung_dateien(bewirtung_id);
"""

# Assistenz: Mitarbeiterin, der die Unternehmer die Freigabe der Reisen anderer Mitarbeiter übertragen
ROLLEN = {"unternehmer": "Unternehmer", "assistenz": "Assistenz", "nutzer": "Nutzer"}
MITARBEITER_ROLLEN = ("nutzer", "assistenz")
ADMIN = "admin"

STANDARD_EINSTELLUNGEN = {
    "firma": "",
    "anschrift": "",
    "abrechnungsart": "unternehmer",  # oder "arbeitnehmer"
    "skr": "03",
    "konto_vma": "4674",
    "konto_fahrt": "4673",
    "konto_uebernachtung": "4666",
    "gegenkonto": "1890",
    "datev_berater": "",
    "datev_mandant": "",
    "wj_beginn_monat": "1",
    "sachkontenlaenge": "4",
    "diktatkuerzel": "RK",
    "buchung_je": "reise",  # oder "monat"
    "km_satz": "0,30",
    "startort": "",
    "logo_kopf": "keins",  # eigen | keins
    "logo_pdf": "keins",
    "firma_strasse": "",
    "firma_plz": "",
    "firma_ort": "",
    "firma_land": "",
    # Firmenfarben (rk/farben.py)
    "farbe_kopf": "#0B2146",
    "farbe_akzent": "#FFBE00",
    "farbe_zweit": "#1F5FAF",
    # Konten für Reisen von Mitarbeitern (Rollen „Nutzer“ und „Assistenz“), steuerfreie Erstattung
    "an_konto_vma": "4664",
    "an_konto_fahrt": "4668",
    "an_konto_uebernachtung": "4666",
    "an_gegenkonto": "1200",
}
AN_KONTEN_SKR04 = {"an_konto_vma": "6664", "an_konto_fahrt": "6668", "an_konto_uebernachtung": "6660",
                   "an_gegenkonto": "1800"}

DATEN_CSV = Path(__file__).parent / "daten" / "pauschalen_2026.csv"


def datenordner() -> Path:
    p = Path(current_app.config["DATEN"])
    p.mkdir(parents=True, exist_ok=True)
    (p / "abrechnungen").mkdir(exist_ok=True)
    (p / "bewirtungen").mkdir(exist_ok=True)
    return p


def db_pfad() -> Path:
    return datenordner() / "reisekosten.sqlite"


# Dateinamen von PDFs und DATEV-Dateien im Ordner „abrechnungen“: nur ein Name, keine Ordnerangaben
ABRECHNUNGSDATEI = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,150}\.(pdf|csv)", re.IGNORECASE)


# Dateien der Bewirtungsbelege im Ordner „bewirtungen“: PDFs sowie Fotos und PDFs der Rechnungen
BEWIRTUNGSDATEI = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,150}\.(pdf|jpg|jpeg|png)", re.IGNORECASE)


def _datei_im_ordner(unterordner: str, muster: re.Pattern, name) -> Path | None:
    if not isinstance(name, str) or not muster.fullmatch(name):
        return None
    ordner = (datenordner() / unterordner).resolve()
    pfad = (ordner / name).resolve()
    return pfad if pfad.parent == ordner else None


def abrechnungsdatei(name) -> Path | None:
    """Pfad einer Datei im Ordner „abrechnungen“, oder None. Die Namen stehen in der Datenbank – eine fremde
    Sicherung darf damit weder Dateien außerhalb des Ordners lesen noch dort welche anlegen."""
    return _datei_im_ordner("abrechnungen", ABRECHNUNGSDATEI, name)


def bewirtungsdatei(name) -> Path | None:
    """Pfad einer Datei im Ordner „bewirtungen“, oder None (gleiche Regeln wie bei den Abrechnungen)."""
    return _datei_im_ordner("bewirtungen", BEWIRTUNGSDATEI, name)


def verbindung() -> sqlite3.Connection:
    if "db" not in g:
        con = sqlite3.connect(db_pfad(), timeout=15)  # schreibt gerade jemand anderes: bis zu 15 Sekunden warten
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA trusted_schema = OFF")  # Funktionen im Schema nur, wenn sie harmlos sind
        con.execute("PRAGMA journal_mode = WAL")
        g.db = con
    return g.db


def schreibsperre(con=None) -> sqlite3.Connection:
    """Beginnt eine Schreib-Transaktion (BEGIN IMMEDIATE): Bis zum commit() oder rollback() warten alle anderen,
    die schreiben wollen. Nötig, wo erst gelesen und abhängig davon geschrieben wird – etwa bei der nächsten freien
    Nummer: Ohne Sperre bekämen zwei gleichzeitige Anfragen dieselbe. Hat die Verbindung in dieser Transaktion schon
    geschrieben, hält sie die Sperre bereits. Endet die Anfrage ohne commit(), wird beim Schließen zurückgerollt."""
    con = con or verbindung()
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    return con


def schliessen(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def jetzt() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# Anmeldungen im Protokoll (Aktion), erfolgreiche und fehlgeschlagene werden nach 12 Monaten gelöscht: Für die
# Sicherheit genügt das, und Anmeldezeiten und Adressen der Mitarbeiter sollen nicht unbegrenzt liegen bleiben.
# Sperren, Wiederherstellungscodes und alle Änderungen bleiben.
ANMELDUNG, FEHLVERSUCH = "Anmeldung", "Anmeldung fehlgeschlagen"
ANMELDUNGEN_AUFBEWAHREN_TAGE = 365


def alte_anmeldungen_loeschen(con) -> int:
    grenze = (datetime.now() - timedelta(days=ANMELDUNGEN_AUFBEWAHREN_TAGE)).strftime("%Y-%m-%dT%H:%M:%S")
    return con.execute("DELETE FROM protokoll WHERE aktion IN (?, ?) AND zeit < ?",
                       (ANMELDUNG, FEHLVERSUCH, grenze)).rowcount


def initialisieren(app):
    with app.app_context():
        con = verbindung()
        aktualisieren(con)
        alte_anmeldungen_loeschen(con)
        anzahl = con.execute("SELECT COUNT(*) FROM pauschalen").fetchone()[0]
        if anzahl == 0:
            pauschalen_aus_csv(con, 2026, DATEN_CSV.read_text(encoding="utf-8"))
            for jahr in (2024, 2025):
                con.execute(
                    "INSERT OR IGNORE INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung)"
                    " VALUES (?, 'Deutschland', '', 28, 14, 20, 'Inland (§ 9 Abs. 4a EStG)', 0)",
                    (jahr,),
                )
        con.commit()
        schliessen()


def aktualisieren(con):
    """Bringt eine (auch ältere oder wiederhergestellte) Datenbank auf den aktuellen Stand."""
    con.executescript(SCHEMA)
    skr_zeile = con.execute("SELECT wert FROM einstellungen WHERE schluessel = 'skr'").fetchone()
    standard = dict(STANDARD_EINSTELLUNGEN)
    if skr_zeile and skr_zeile[0] == "04":
        standard.update(AN_KONTEN_SKR04)
    _migrieren(con)
    for k, v in standard.items():
        con.execute("INSERT OR IGNORE INTO einstellungen (schluessel, wert) VALUES (?, ?)", (k, v))
    con.commit()


def _spalte_fehlt(con, tabelle: str, spalte: str) -> bool:
    return spalte not in {z[1] for z in con.execute(f"PRAGMA table_info({tabelle})")}


def _migrieren(con):
    """Ergänzt Spalten und Verknüpfungen in bestehenden Datenbanken (ältere Versionen)."""
    for tabelle, spalte, typ in (("reisen", "erstattet_am", "TEXT"), ("abrechnungen", "pdf_storno", "TEXT"),
                                 ("abrechnungen", "csv_storno", "TEXT"), ("reisen", "nutzer_id", "INTEGER"),
                                 ("abrechnungen", "nutzer_id", "INTEGER"), ("abrechnungen", "posten_json", "TEXT"),
                                 ("abrechnungen", "art", "TEXT"), ("protokoll", "nutzer", "TEXT"),
                                 ("reisen", "festgeschrieben_am", "TEXT"), ("reisen", "freigegeben_am", "TEXT"),
                                 ("reisen", "freigegeben_von", "TEXT"), ("reisen", "storniert_am", "TEXT"),
                                 ("reisen", "storniert_von", "TEXT"), ("reisen", "storno_grund", "TEXT"),
                                 ("reisen", "kopie_von", "INTEGER"),
                                 # ab 1.16: Ort, Datum und Unterschriften auf dem PDF, Zwei-Faktor-Anmeldung
                                 ("abrechnungen", "ort", "TEXT"), ("abrechnungen", "unterschrieben_am", "TEXT"),
                                 ("abrechnungen", "unterschrift_json", "TEXT"),
                                 ("nutzer", "otp_geheimnis", "TEXT"), ("nutzer", "otp_seit", "TEXT"),
                                 ("nutzer", "otp_schritt", "INTEGER NOT NULL DEFAULT 0"), ("nutzer", "otp_codes", "TEXT"),
                                 ("nutzer", "otp_fehler", "INTEGER NOT NULL DEFAULT 0"), ("nutzer", "otp_sperre", "TEXT"),
                                 # ab 1.17: Hinweise (i) an den Eingabefeldern, je Person abschaltbar
                                 ("nutzer", "tipps", "INTEGER NOT NULL DEFAULT 1"),
                                 # ab 1.17: Anmeldung mit Microsoft Entra ID (Adresse, Objekt-ID, nur Microsoft)
                                 ("nutzer", "ms_adresse", "TEXT NOT NULL DEFAULT ''"), ("nutzer", "ms_oid", "TEXT"),
                                 ("nutzer", "ms_nur", "INTEGER NOT NULL DEFAULT 0"),
                                 # ab 1.18: Bewirtungsbeleg zu einer Reise, Mahlzeit (f, m, a) für die Kürzung
                                 ("bewirtungen", "reise_id", "INTEGER"),
                                 ("bewirtungen", "mahlzeit", "TEXT NOT NULL DEFAULT ''")):
        if _spalte_fehlt(con, tabelle, spalte):
            con.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} {typ}")
    # Status je Reise (ab 1.11): entwurf → festgeschrieben → freigegeben, oder storniert.
    # Bis dahin war eine Reise nur „offen“ oder in einer Abrechnung – die gilt als freigegeben.
    if _spalte_fehlt(con, "reisen", "status"):
        con.execute("ALTER TABLE reisen ADD COLUMN status TEXT NOT NULL DEFAULT 'entwurf'")
        con.execute("UPDATE reisen SET status = 'freigegeben', "
                    "festgeschrieben_am = COALESCE((SELECT erstellt FROM abrechnungen a WHERE a.id = reisen.abrechnung_id), geaendert), "
                    "freigegeben_am = COALESCE((SELECT erstellt FROM abrechnungen a WHERE a.id = reisen.abrechnung_id), geaendert) "
                    "WHERE abrechnung_id IS NOT NULL")
    con.execute("CREATE INDEX IF NOT EXISTS idx_reisen_nutzer ON reisen(nutzer_id)")
    _admin_anlegen(con)
    # Verlauf: welche Reise war in welcher Abrechnung (auch stornierte)
    con.execute("INSERT OR IGNORE INTO reise_abrechnung (reise_id, abrechnung_id) "
                "SELECT id, abrechnung_id FROM reisen WHERE abrechnung_id IS NOT NULL")
    nr_zu_id = {z[0]: z[1] for z in con.execute("SELECT nr, id FROM reisen")}
    abr_zu_id = {z[0]: z[1] for z in con.execute("SELECT nr, id FROM abrechnungen")}
    for z in con.execute("SELECT objekt, details FROM protokoll WHERE aktion = 'Abrechnung erstellt'").fetchall():
        try:
            reisen = json.loads(z[1] or "{}").get("reisen", [])
        except ValueError:
            continue
        for nr in reisen:
            if nr in nr_zu_id and z[0] in abr_zu_id:
                con.execute("INSERT OR IGNORE INTO reise_abrechnung (reise_id, abrechnung_id) VALUES (?, ?)",
                            (nr_zu_id[nr], abr_zu_id[z[0]]))


def _einstellung(con, schluessel: str) -> str | None:
    zeile = con.execute("SELECT wert FROM einstellungen WHERE schluessel = ?", (schluessel,)).fetchone()
    return zeile[0] if zeile else None


def _admin_anlegen(con):
    """Beim ersten Start (oder beim Umstieg von Version 1.6 und älter) das Konto „admin“ anlegen.

    Bis 1.6 gab es nur ein Passwort und einen Namen in den Einstellungen. Beides geht auf den
    Admin über, ebenso alle vorhandenen Reisen und Abrechnungen."""
    if con.execute("SELECT COUNT(*) FROM nutzer").fetchone()[0] == 0:
        alt_hash = _einstellung(con, "passwort_hash")
        try:
            version = int(_einstellung(con, "passwort_version") or 0) + 1
        except ValueError:
            version = 1
        con.execute(
            "INSERT INTO nutzer (benutzername, name, rolle, passwort_hash, passwort_version, muss_aendern, aktiv,"
            " steuersatz, erstellt) VALUES (?, ?, 'unternehmer', ?, ?, ?, 1, ?, ?)",
            (ADMIN, (_einstellung(con, "name") or "").strip(), alt_hash or None, version, 0 if alt_hash else 1,
             _einstellung(con, "steuersatz") or "40", jetzt()),
        )
        con.execute("INSERT INTO protokoll (zeit, aktion, objekt, details, nutzer) VALUES (?, ?, ?, ?, 'system')",
                    (jetzt(), "Benutzer angelegt", ADMIN, json.dumps({"rolle": "unternehmer", "start": True})))
    erster = con.execute("SELECT id FROM nutzer WHERE rolle = 'unternehmer' ORDER BY id LIMIT 1").fetchone()
    if erster:
        con.execute("UPDATE reisen SET nutzer_id = ? WHERE nutzer_id IS NULL", (erster[0],))
        con.execute("UPDATE abrechnungen SET nutzer_id = ? WHERE nutzer_id IS NULL", (erster[0],))
    # Alte Einzelanmeldung und persönliche Werte liegen jetzt beim Benutzer
    con.execute("DELETE FROM einstellungen WHERE schluessel IN "
                "('passwort_hash', 'passwort_version', 'name', 'steuersatz')")


def naechste_laufnummer(kreis: str, hoechste_vorhanden: int) -> int:
    """Nächste laufende Nummer eines Nummernkreises (z. B. „R-2026“). Gelöschte Entwürfe geben ihre Nummer nicht
    wieder frei: Der höchste je vergebene Wert steht zusätzlich in der Tabelle `einstellungen` (Schlüssel
    „nummernkreis:R-2026“). Gespeichert wird mit dem Commit des Aufrufers. Der Aufrufer ruft vorher schreibsperre()
    auf, damit auch sein Wert für `hoechste_vorhanden` nicht veraltet ist."""
    con = schreibsperre()
    schluessel = f"nummernkreis:{kreis}"
    z = con.execute("SELECT wert FROM einstellungen WHERE schluessel = ?", (schluessel,)).fetchone()
    try:
        bisher = int(z["wert"]) if z else 0
    except (TypeError, ValueError):
        bisher = 0
    neu = max(hoechste_vorhanden, bisher) + 1
    con.execute("INSERT INTO einstellungen (schluessel, wert) VALUES (?, ?) "
                "ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert", (schluessel, str(neu)))
    return neu


# „1.200“ oder „12.345.678“: Punkte nur als Tausenderpunkte (ohne Komma, keine führende Null)
TAUSENDERPUNKTE = re.compile(r"-?[1-9]\d{0,2}(\.\d{3})+")


def zahl(text) -> float:
    """Zahl aus einem Eingabefeld: „1.234,5“, „1234,5“ und „1234.5“ sind 1234,5. Ein Punkt vor genau drei Ziffern ist
    ein Tausenderpunkt („1.200“ = 1200) – so schreibt man es in Deutschland, und so zeigt PauschPilot Zahlen an.
    „2.50“ und „0.300“ bleiben Dezimalzahlen."""
    t = str(text or "").strip().replace("€", "").replace(" ", "")
    if not t:
        return 0.0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif TAUSENDERPUNKTE.fullmatch(t):
        t = t.replace(".", "")
    wert = float(t)
    if not math.isfinite(wert):  # „inf“, „nan“ oder zu groß (1e400) – würde später überall Fehler auslösen
        raise ValueError(f"„{str(text).strip()[:20]}“ ist keine gültige Zahl.")
    return wert


_DATUM_FORM = re.compile(r"\d{4}-\d{2}-\d{2}")
_ZEIT_FORM = re.compile(r"\d{2}:\d{2}")
_MONAT_FORM = re.compile(r"\d{4}-\d{2}")


def datum_streng(text) -> date:
    """Datum genau in der Form JJJJ-MM-TT (so sendet es jedes Datumsfeld), Jahr 2000 bis 2100.
    `date.fromisoformat` allein nähme auch „2026-W11-2“ oder „20260310“ an – das bringt später Seiten zum Absturz."""
    t = str(text or "").strip()
    if not _DATUM_FORM.fullmatch(t):
        raise ValueError(f"„{t[:20]}“ ist kein gültiges Datum.")
    d = date.fromisoformat(t)
    if not 2000 <= d.year <= 2100:
        raise ValueError(f"„{t}“ liegt außerhalb der Jahre 2000 bis 2100.")
    return d


def uhrzeit_streng(text) -> time:
    """Uhrzeit genau in der Form HH:MM (ohne Sekunden und ohne Zeitzone)."""
    t = str(text or "").strip()
    if not _ZEIT_FORM.fullmatch(t):
        raise ValueError(f"„{t[:20]}“ ist keine gültige Uhrzeit.")
    return time.fromisoformat(t)


def monat_streng(text) -> tuple[int, int]:
    """Monat in der Form JJJJ-MM → (Jahr, Monat)."""
    t = str(text or "").strip()
    if not _MONAT_FORM.fullmatch(t):
        raise ValueError(f"„{t[:20]}“ ist kein gültiger Monat.")
    jahr, monat = int(t[:4]), int(t[5:])
    if not (2000 <= jahr <= 2100 and 1 <= monat <= 12):
        raise ValueError(f"„{t}“ ist kein gültiger Monat.")
    return jahr, monat


PAUSCHALE_HOECHSTENS = 1000  # Euro je Tag bzw. Nacht – die höchsten BMF-Sätze liegen weit darunter
CSV_SPALTEN = ("Land", "Ort", "24h", "An-/Abreisetag", "Übernachtung", "Hinweis")


def pauschalen_betraege(voll, teil, nacht) -> tuple[float, float, float]:
    """Beträge einer Pauschalenzeile prüfen (in Euro). Ein leeres Feld ist ein Fehler und wird nicht still zu 0 €.
    Wirft ValueError mit einer kurzen Beschreibung."""
    werte = []
    for text, name in ((voll, CSV_SPALTEN[2]), (teil, CSV_SPALTEN[3]), (nacht, CSV_SPALTEN[4])):
        if not str(text or "").strip():
            raise ValueError(f"Betrag „{name}“ fehlt.")
        try:
            wert = zahl(text)
        except ValueError:
            raise ValueError(f"Betrag „{name}“ ist keine gültige Zahl ({str(text).strip()[:20]}).") from None
        if not 0 <= wert <= PAUSCHALE_HOECHSTENS:
            raise ValueError(f"Betrag „{name}“ muss zwischen 0 und {PAUSCHALE_HOECHSTENS} € liegen.")
        werte.append(wert)
    voll_w, teil_w, nacht_w = werte
    if voll_w <= 0:
        raise ValueError(f"Betrag „{CSV_SPALTEN[2]}“ muss größer als 0 € sein.")
    if teil_w > voll_w:
        raise ValueError(f"Betrag „{CSV_SPALTEN[3]}“ ist höher als der Satz für 24 Stunden.")
    return voll_w, teil_w, nacht_w


def pauschalen_aus_csv(con, jahr: int, text: str) -> int:
    """CSV (Land;Ort;24h;An-/Abreisetag;Übernachtung;Hinweis) für ein Jahr einlesen.

    Bestehende Werte des Jahres werden nur ersetzt, wenn die ganze Datei in Ordnung ist. Sonst ValueError mit
    den ersten Fehlern (Zeilennummern wie in Excel) – dann bleibt alles, wie es war."""
    erste = next((z for z in text.splitlines() if z.strip()), "")
    if erste and ";" not in erste and ("," in erste or "\t" in erste):
        raise ValueError("Die Datei ist nicht mit Semikolon getrennt. Speichere sie in Excel als „CSV (Trennzeichen-"
                         "getrennt)“ oder nimm die Import-Datei von der PauschPilot-Website.")
    zeilen, fehler, gesehen = [], [], set()
    leser = csv.reader(io.StringIO(text, newline=""), delimiter=";")
    erste_zeile = True
    for z in leser:
        nr = leser.line_num
        if not any(s.strip() for s in z):
            continue
        if erste_zeile and z[0].strip().lower() == CSV_SPALTEN[0].lower():
            erste_zeile = False
            if [s.strip().lower() for s in z[:5]] != [s.lower() for s in CSV_SPALTEN[:5]]:
                fehler.append(f"Zeile {nr}: Die Kopfzeile muss „{';'.join(CSV_SPALTEN)}“ lauten.")
            continue
        erste_zeile = False
        if len(z) < 5:
            fehler.append(f"Zeile {nr}: Es sind nur {len(z)} Spalten, nötig sind mindestens 5.")
            continue
        if any(s.strip() for s in z[6:]):
            fehler.append(f"Zeile {nr}: Zu viele Spalten. Steht im Hinweis ein Semikolon? Dann den Hinweis in "
                          "Anführungszeichen setzen.")
            continue
        land, ort, voll, teil, nacht, hinweis = [s.strip() for s in (z + [""])[:6]]
        if not land:
            fehler.append(f"Zeile {nr}: Das Land fehlt.")
            continue
        schluessel = (land.lower(), ort.lower())
        if schluessel in gesehen:
            fehler.append(f"Zeile {nr}: „{land}{' – ' + ort if ort else ''}“ steht doppelt in der Datei.")
            continue
        gesehen.add(schluessel)
        try:
            v, t, n = pauschalen_betraege(voll, teil, nacht)
        except ValueError as err:
            fehler.append(f"Zeile {nr} ({land}): {err}")
            continue
        zeilen.append((jahr, land, ort, v, t, n, hinweis, nr))
    if fehler:
        rest = len(fehler) - 3
        raise ValueError(" ".join(fehler[:3]) + (f" … und {rest} weitere." if rest > 0 else ""))
    if not zeilen:
        raise ValueError("In der Datei wurden keine Zeilen gefunden.")
    if not any(z[1] == "Deutschland" for z in zeilen):
        zeilen.insert(0, (jahr, "Deutschland", "", 28.0, 14.0, 20.0, "Inland (§ 9 Abs. 4a EStG)", -1))
    con.execute("DELETE FROM pauschalen WHERE jahr = ?", (jahr,))
    con.executemany(
        "INSERT OR REPLACE INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        zeilen,
    )
    return len(zeilen)


def einstellungen() -> dict:
    con = verbindung()
    werte = dict(STANDARD_EINSTELLUNGEN)
    for z in con.execute("SELECT schluessel, wert FROM einstellungen"):
        werte[z["schluessel"]] = z["wert"]
    return werte


def speichere_einstellungen(werte: dict):
    con = verbindung()
    for k, v in werte.items():
        con.execute(
            "INSERT INTO einstellungen (schluessel, wert) VALUES (?, ?) "
            "ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
            (k, v),
        )
    protokolliere("Einstellungen geändert", "einstellungen", werte)
    con.commit()


def protokolliere(aktion: str, objekt: str = "", details=None):
    con = verbindung()
    wer = g.get("nutzer")
    con.execute(
        "INSERT INTO protokoll (zeit, aktion, objekt, details, nutzer) VALUES (?, ?, ?, ?, ?)",
        (jetzt(), aktion, objekt, json.dumps(details, ensure_ascii=False, default=str) if details is not None else None,
         wer["benutzername"] if wer else "system"),
    )


GEHEIMSCHLUESSEL = ".geheimschluessel"


def geheimschluessel(pfad: Path) -> bytes:
    """Schlüssel, mit dem die Anmelde-Cookies signiert sind. Fehlt die Datei oder ist sie leer bzw. zu kurz
    (z. B. nach einem Absturz beim Schreiben), entsteht ein neuer – dann sind alle einmal abgemeldet."""
    pfad.mkdir(parents=True, exist_ok=True)
    datei = pfad / GEHEIMSCHLUESSEL
    try:
        schluessel = datei.read_bytes()
    except FileNotFoundError:
        schluessel = b""
    if len(schluessel) < 16:
        return neuer_geheimschluessel(pfad)
    try:
        os.chmod(datei, 0o600)  # nur für den Dienst selbst lesbar
    except OSError:
        pass
    return schluessel


def neuer_geheimschluessel(pfad: Path) -> bytes:
    """Neuen Schlüssel erzeugen und sicher speichern (erst vollständig schreiben, dann austauschen).
    Alle bisherigen Anmelde-Cookies gelten danach nicht mehr."""
    schluessel = os.urandom(32)
    datei = pfad / GEHEIMSCHLUESSEL
    neu = pfad / (GEHEIMSCHLUESSEL + ".neu")
    fd = os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(schluessel)
        f.flush()
        os.fsync(f.fileno())
    os.replace(neu, datei)
    return schluessel


OTP_AUS = ("otp_geheimnis = NULL, otp_seit = NULL, otp_schritt = 0, otp_codes = NULL, otp_fehler = 0, "
           "otp_sperre = NULL")


# Startpasswörter, die öffentlich bekannt oder zu leicht zu erraten sind. Damit meldet sich niemand an –
# sonst könnte jemand anderes schneller sein als der Betreiber und sich die Instanz nehmen.
STARTPASSWORT_MIN = 10
BEKANNTE_STARTPASSWOERTER = {"admin", "bitteaendern", "bitte-aendern", "passwort", "password", "changeme",
                             "startpasswort", "pauschpilot"}


def startpasswort_unsicher(passwort: str) -> bool:
    p = (passwort or "").strip()
    return len(p) < STARTPASSWORT_MIN or p.lower() in BEKANNTE_STARTPASSWOERTER


NOTFALL_MERKER = ".passwort_zurueckgesetzt"


def notfall_zugang(app, gewuenscht: bool) -> None:
    """RK_PASSWORT_ZURUECKSETZEN: setzt das Konto „admin“ genau einmal zurück, nicht bei jedem Neustart.

    Ausgeführt wird der Reset nur, wenn die Variable gesetzt ist und es noch keine Merkdatei im Datenordner
    gibt. Solange die Variable stehen bleibt, gibt es bei jedem Start nur eine Warnung im Log (und in der
    App ein Band für Unternehmer). Wird die Variable entfernt, verschwindet die Merkdatei beim nächsten
    Start; danach wirkt ein erneutes Setzen wieder."""
    merker = Path(app.config["DATEN"]) / NOTFALL_MERKER
    if not gewuenscht:
        merker.unlink(missing_ok=True)
        return
    if merker.exists():
        app.logger.warning(
            "RK_PASSWORT_ZURUECKSETZEN ist noch gesetzt. Das Konto „admin“ wurde schon am %s zurückgesetzt und "
            "wird nicht erneut zurückgesetzt. Bitte die Zeile in der docker-compose.yml wieder mit # "
            "auskommentieren und das Projekt neu starten.", merker.read_text(encoding="utf-8").strip() or "?")
        return
    passwort_zuruecksetzen(app)
    merker.write_text(jetzt(), encoding="utf-8")
    with app.app_context():
        namen = [z[0] for z in verbindung().execute(
            "SELECT benutzername FROM nutzer WHERE rolle = 'unternehmer' AND aktiv = 1 ORDER BY benutzername")]
        schliessen()
    app.logger.warning(
        "Das Konto „admin“ wurde zurückgesetzt (RK_PASSWORT_ZURUECKSETZEN). Bitte jetzt anmelden, dann die Zeile "
        "wieder auskommentieren und neu starten. Aktive Unternehmer-Konten: %s – prüfe, ob du alle kennst.",
        ", ".join(namen))


def passwort_zuruecksetzen(app):
    """Notfall-Zugang: Das Konto „admin“ gilt wieder mit dem Startpasswort (RK_PASSWORT),
    ist aktiv, hat die Rolle Unternehmer und muss das Passwort bei der Anmeldung ändern.
    Eine Zwei-Faktor-Anmeldung des Kontos wird dabei ausgeschaltet (z. B. Handy verloren)."""
    with app.app_context():
        con = verbindung()
        zeile = con.execute("SELECT id FROM nutzer WHERE benutzername = ?", (ADMIN,)).fetchone()
        if zeile is None:
            con.execute("INSERT INTO nutzer (benutzername, name, rolle, muss_aendern, erstellt) "
                        "VALUES (?, 'Administrator', 'unternehmer', 1, ?)", (ADMIN, jetzt()))
        else:
            con.execute("UPDATE nutzer SET passwort_hash = NULL, passwort_version = passwort_version + 1, "
                        f"muss_aendern = 1, aktiv = 1, rolle = 'unternehmer', {OTP_AUS} WHERE id = ?", (zeile[0],))
        protokolliere("Admin-Passwort zurückgesetzt (RK_PASSWORT_ZURUECKSETZEN)", ADMIN)
        con.commit()
        schliessen()
