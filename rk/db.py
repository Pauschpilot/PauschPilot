import csv
import json
import os
import sqlite3
from datetime import datetime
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
CREATE INDEX IF NOT EXISTS idx_reisen_ende ON reisen(ende);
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
    return p


def db_pfad() -> Path:
    return datenordner() / "reisekosten.sqlite"


def verbindung() -> sqlite3.Connection:
    if "db" not in g:
        con = sqlite3.connect(db_pfad())
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        g.db = con
    return g.db


def schliessen(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def jetzt() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def initialisieren(app):
    with app.app_context():
        con = verbindung()
        aktualisieren(con)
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
                                 ("reisen", "kopie_von", "INTEGER")):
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


def zahl(text) -> float:
    t = str(text or "").strip().replace("€", "").replace(" ", "")
    if not t:
        return 0.0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    return float(t)


def pauschalen_aus_csv(con, jahr: int, text: str) -> int:
    """CSV (Land;Ort;24h;An-/Abreisetag;Übernachtung;Hinweis) für ein Jahr einlesen.
    Bestehende Werte des Jahres werden ersetzt."""
    zeilen = []
    leser = csv.reader(text.splitlines(), delimiter=";")
    for i, z in enumerate(leser):
        if not z or not z[0].strip():
            continue
        if z[0].strip().lower() == "land":
            continue
        z = (z + [""] * 6)[:6]
        land, ort, voll, teil, nacht, hinweis = [s.strip() for s in z]
        zeilen.append((jahr, land, ort, zahl(voll), zahl(teil), zahl(nacht), hinweis, i))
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


def geheimschluessel(pfad: Path) -> bytes:
    pfad.mkdir(parents=True, exist_ok=True)
    datei = pfad / ".geheimschluessel"
    if datei.exists():
        return datei.read_bytes()
    schluessel = os.urandom(32)
    datei.write_bytes(schluessel)
    return schluessel


def passwort_zuruecksetzen(app):
    """Notfall-Zugang: Das Konto „admin“ gilt wieder mit dem Startpasswort (RK_PASSWORT),
    ist aktiv, hat die Rolle Unternehmer und muss das Passwort bei der Anmeldung ändern."""
    with app.app_context():
        con = verbindung()
        zeile = con.execute("SELECT id FROM nutzer WHERE benutzername = ?", (ADMIN,)).fetchone()
        if zeile is None:
            con.execute("INSERT INTO nutzer (benutzername, name, rolle, muss_aendern, erstellt) "
                        "VALUES (?, 'Administrator', 'unternehmer', 1, ?)", (ADMIN, jetzt()))
        else:
            con.execute("UPDATE nutzer SET passwort_hash = NULL, passwort_version = passwort_version + 1, "
                        "muss_aendern = 1, aktiv = 1, rolle = 'unternehmer' WHERE id = ?", (zeile[0],))
        protokolliere("Admin-Passwort zurückgesetzt (RK_PASSWORT_ZURUECKSETZEN)", ADMIN)
        con.commit()
        schliessen()
