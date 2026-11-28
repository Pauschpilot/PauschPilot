"""Ablauf-Tests der Web-Anwendung: Anmeldung, Rollen, Trennung der Personen, Abrechnung, Migration."""
import io
import json
import re
import sqlite3
import zipfile

from werkzeug.security import generate_password_hash

from conftest import START
from rk import VERSION, create_app, instanz_kennung


def anmelden(client, benutzer, passwort):
    return client.post("/anmelden", data={"benutzername": benutzer, "passwort": passwort})


def admin_einrichten(app, name="Max Admin"):
    c = app.test_client()
    anmelden(c, "admin", START)
    c.post("/passwort", data={"alt": START, "neu": "admin-geheim-1", "neu2": "admin-geheim-1"})
    c.post("/profil", data={"name": name, "steuersatz": "42"})
    c.post("/einstellungen", data={"firma": "Muster GmbH", "abrechnungsart": "unternehmer", "skr": "03",
                                   "konto_vma": "4674", "konto_fahrt": "4673", "konto_uebernachtung": "4676",
                                   "gegenkonto": "1890", "an_konto_vma": "4664", "an_konto_fahrt": "4668",
                                   "an_konto_uebernachtung": "4666", "an_gegenkonto": "1200",
                                   "datev_berater": "1001", "datev_mandant": "1", "wj_beginn_monat": "1",
                                   "sachkontenlaenge": "4", "diktatkuerzel": "RK", "buchung_je": "reise",
                                   "km_satz": "0,30", "logo_kopf": "keins", "logo_pdf": "keins"})
    return c


def mitarbeiter_anlegen(admin, benutzername="erika", name="Erika Musterfrau", rolle="nutzer"):
    return admin.post("/benutzer", data={"benutzername": benutzername, "name": name, "rolle": rolle,
                                         "passwort": "erstes-pw-123", "passwort2": "erstes-pw-123"})


def als(app, benutzername):
    c = app.test_client()
    anmelden(c, benutzername, "erstes-pw-123")
    c.post("/passwort", data={"alt": "erstes-pw-123", "neu": "eigenes-pw-123", "neu2": "eigenes-pw-123"})
    return c


def reise(client, tag="2026-03-10", ende_tag=None, ziel="Hamburg", **mehr):
    daten = {"beginn_datum": tag, "beginn_zeit": "06:00", "ende_datum": ende_tag or tag, "ende_zeit": "20:00",
             "ziel": ziel, "land": "Deutschland", "anlass": "Kundentermin", "tage_json": "{}"}
    daten.update(mehr)
    return client.post("/reise/neu", data=daten)


def einreichen_und_freigeben(ma, admin, eid, von="2026-03-01", bis="2026-03-31"):
    """Neuer Ablauf: Mitarbeiter schreibt fest, Führungskraft gibt frei."""
    ma.post("/abrechnung/festschreiben", data={"von": von, "bis": bis})
    admin.post("/abrechnung/freigeben", data={"fuer": str(eid)})


def db(app):
    con = sqlite3.connect(f"{app.config['DATEN']}/reisekosten.sqlite")
    con.row_factory = sqlite3.Row
    return con


def test_admin_startpasswort_und_pflichtwechsel(app):
    c = app.test_client()
    assert c.get("/").status_code == 302
    r = anmelden(c, "admin", "falsch")
    assert "stimmt nicht" in r.get_data(as_text=True)
    r = anmelden(c, "admin", START)
    assert r.status_code == 302
    r = c.get("/")
    assert r.status_code == 302 and "/profil" in r.location  # erst Passwort ändern
    c.post("/passwort", data={"alt": START, "neu": "neues-pw-123", "neu2": "neues-pw-123"})
    assert c.get("/").status_code == 200
    # Startpasswort gilt danach nicht mehr
    c2 = app.test_client()
    anmelden(c2, "admin", START)
    assert c2.get("/").status_code == 302


def test_keine_selbstregistrierung(app):
    c = app.test_client()
    assert c.get("/registrieren").status_code in (302, 404)
    assert c.post("/benutzer", data={"benutzername": "x"}).status_code == 302  # nur nach Anmeldung
    seite = c.get("/anmelden").get_data(as_text=True)
    assert "registrier" not in seite.lower()
    assert "Die clevere Abrechnung von Verpflegungspauschalen" in seite


def test_rollen_und_rechte(app):
    admin = admin_einrichten(app)
    r = mitarbeiter_anlegen(admin)
    assert r.status_code == 302
    erika = als(app, "erika")
    assert erika.get("/").status_code == 200
    for pfad in ("/einstellungen", "/benutzer", "/pauschalen", "/sicherung", "/sicherung/herunterladen"):
        assert erika.get(pfad).status_code == 403, pfad
    seite = erika.get("/").get_data(as_text=True)
    assert "Systemeinstellungen" not in seite and "Über PauschPilot" in seite
    # doppelter Benutzername, schwacher Name
    r = mitarbeiter_anlegen(admin)
    assert "gibt es schon" in admin.get("/benutzer").get_data(as_text=True) or r.status_code == 200


def test_trennung_der_personen_und_ueberschneidung(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(admin, ziel="Berlin")
    reise(erika, ziel="Hamburg")
    con = db(app)
    zeilen = {z["ziel"]: dict(z) for z in con.execute("SELECT * FROM reisen")}
    assert zeilen["Berlin"]["nutzer_id"] != zeilen["Hamburg"]["nutzer_id"]
    # Erika sieht nur ihre Reise, die des Admins gibt es für sie nicht
    seite = erika.get("/?jahr=2026").get_data(as_text=True)
    assert "Hamburg" in seite and "Berlin" not in seite
    assert erika.get(f"/reise/{zeilen['Berlin']['id']}").status_code == 404
    assert erika.post(f"/reise/{zeilen['Berlin']['id']}/loeschen").status_code == 404
    # Admin: eigene Sicht ohne Erika, Mitarbeiter-Sicht mit Erika
    assert "Hamburg" not in admin.get("/?jahr=2026").get_data(as_text=True)
    seite = admin.get("/?jahr=2026&wer=mitarbeiter").get_data(as_text=True)
    assert "Hamburg" in seite and "Erika Musterfrau" in seite
    # Gleicher Tag, verschiedene Personen: beide bekommen die volle Pauschale (keine Verrechnung)
    from rk.dienste import alle_reisen
    with app.test_request_context():
        werte = {x["daten"]["ziel"]: x["ergebnis"]["summen"]["vma"] for x in alle_reisen()}
    assert werte == {"Berlin": 1400, "Hamburg": 1400}


def test_mitarbeiter_uebernachtung_und_konten(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    naechte = json.dumps({"2026-03-10": {"u": True}, "2026-03-11": {"u": True}})
    reise(erika, tag="2026-03-10", ende_tag="2026-03-12", tage_json=naechte)
    reise(admin, tag="2026-03-10", ende_tag="2026-03-12", tage_json=naechte)
    con = db(app)
    erika_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    assert erika.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"}).status_code == 403
    einreichen_und_freigeben(erika, admin, erika_id)
    r = admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(erika_id)})
    assert r.status_code == 302
    a = dict(con.execute("SELECT * FROM abrechnungen").fetchone())
    assert a["nutzer_id"] == erika_id and a["art"] == "mitarbeiter"
    posten = json.loads(a["posten_json"])
    assert {p["konto"] for p in posten} == {"4664", "4666"} and {p["gegenkonto"] for p in posten} == {"1200"}
    assert any("E. Musterfrau" in p["text"] for p in posten)
    assert any(p["art"] == "uebernachtung" and p["betrag"] == 4000 for p in posten)
    # Nutzer: PDF ja, DATEV nein, Storno nein
    assert erika.get(f"/abrechnung/{a['id']}/pdf").status_code == 200
    for art in ("csv", "zip"):
        assert erika.get(f"/abrechnung/{a['id']}/{art}").status_code == 403
    assert erika.post(f"/abrechnung/{a['id']}/stornieren").status_code == 403
    # Unternehmer: CSV ja, Mitarbeiterkonten in der Datei
    csv = admin.get(f"/abrechnung/{a['id']}/csv").get_data().decode("cp1252")
    assert ";4664;1200;" in csv and "E. Musterfrau" in csv
    # Admin als Unternehmer: keine Übernachtungspauschale
    from rk.dienste import alle_reisen
    with app.test_request_context():
        admin_reise = [x for x in alle_reisen() if x["nutzer_id"] != erika_id][0]
    assert admin_reise["ergebnis"]["summen"]["uebernachtung"] == 0
    # Storno durch Unternehmer nutzt die gespeicherten Buchungen; Mitarbeiter-Reisen bleiben freigegeben
    assert admin.post(f"/abrechnung/{a['id']}/stornieren").status_code == 302
    assert {z[0] for z in con.execute("SELECT status FROM reisen WHERE nutzer_id = ?", (erika_id,))} == {"freigegeben"}
    a = dict(con.execute("SELECT * FROM abrechnungen").fetchone())
    assert a["status"] == "storniert" and a["csv_storno"]
    storno = admin.get(f"/abrechnung/{a['id']}/storno").get_data().decode("cp1252")
    assert ";4664;1200;" in storno and "Storno VMA E. Musterfrau" in storno
    # Erika sieht ihre stornierte Abrechnung mit Wasserzeichen
    assert erika.get(f"/abrechnung/{a['id']}/pdf").status_code == 200


def test_unternehmer_rechnet_fuer_mitarbeiter_ab(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    con = db(app)
    erika_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    reise(admin, nutzer_id=str(erika_id), ziel="München")
    z = con.execute("SELECT nutzer_id FROM reisen").fetchone()
    assert z[0] == erika_id
    seite = admin.get(f"/abrechnung?monat=2026-03&fuer={erika_id}").get_data(as_text=True)
    assert "noch nicht freigegeben" in seite and "4664" not in seite      # Entwurf: noch nicht abrechenbar
    rid_muenchen = con.execute("SELECT id FROM reisen WHERE ziel = 'München'").fetchone()[0]
    admin.post(f"/reise/{rid_muenchen}/freigeben")                         # Führungskraft gibt direkt frei
    seite = admin.get(f"/abrechnung?monat=2026-03&fuer={erika_id}").get_data(as_text=True)
    assert "Abrechnung für den Steuerberater – Erika Musterfrau" in seite and "4664" in seite
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(erika_id)})
    assert con.execute("SELECT nutzer_id FROM abrechnungen").fetchone()[0] == erika_id
    # Nutzer kann keine Reise für andere anlegen
    erika = als(app, "erika")
    admin_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'admin'").fetchone()[0]
    reise(erika, nutzer_id=str(admin_id), ziel="Köln")
    assert con.execute("SELECT nutzer_id FROM reisen WHERE ziel = 'Köln'").fetchone()[0] == erika_id
    # Erstattung vermerken nur Unternehmer und erst nach der Freigabe
    rid = con.execute("SELECT id FROM reisen WHERE ziel = 'Köln'").fetchone()[0]
    assert erika.post(f"/reise/{rid}/erstattet", data={"erstattet": "1"}).status_code == 403
    admin.post(f"/reise/{rid}/erstattet", data={"erstattet": "1"})
    assert con.execute("SELECT erstattet_am FROM reisen WHERE id = ?", (rid,)).fetchone()[0] is None
    admin.post(f"/reise/{rid}/freigeben")
    admin.post(f"/reise/{rid}/erstattet", data={"erstattet": "1"})
    assert con.execute("SELECT erstattet_am FROM reisen WHERE id = ?", (rid,)).fetchone()[0] is not None


def test_statistik_je_rolle(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika)
    reise(admin, ziel="Berlin")
    s = erika.get("/statistik?jahr=2026").get_data(as_text=True)
    assert "nicht dem Finanzamt geschenkt" not in s and "Mitarbeiter</a>" not in s
    assert erika.get("/statistik?jahr=2026&ansicht=mitarbeiter").get_data(as_text=True).count("Berlin") == 0
    s = admin.get("/statistik?jahr=2026").get_data(as_text=True)
    assert "nicht dem Finanzamt geschenkt" in s and "Mitarbeiter</a>" in s and "Berlin" in s
    s = admin.get("/statistik?jahr=2026&ansicht=mitarbeiter").get_data(as_text=True)
    assert "Deine Mitarbeiter haben 2026" in s and "Erika Musterfrau" in s and "Berlin" not in s
    assert "nicht dem Finanzamt geschenkt" not in s


def test_benutzerverwaltung_schutz(app):
    admin = admin_einrichten(app)
    con = db(app)
    admin_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'admin'").fetchone()[0]
    # sich selbst nicht sperren oder herabstufen
    admin.post(f"/benutzer/{admin_id}", data={"name": "Max Admin", "rolle": "nutzer"})
    z = con.execute("SELECT rolle, aktiv FROM nutzer WHERE id = ?", (admin_id,)).fetchone()
    assert tuple(z) == ("unternehmer", 1)
    # Mitarbeiter deaktivieren -> Sitzung ungültig, Anmeldung gesperrt
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    admin.post(f"/benutzer/{eid}", data={"name": "Erika Musterfrau", "rolle": "nutzer"})
    assert erika.get("/").status_code == 302
    c = app.test_client()
    anmelden(c, "erika", "eigenes-pw-123")
    assert c.get("/").status_code == 302
    # Benutzer ohne Reisen löschbar, mit Reisen nicht
    mitarbeiter_anlegen(admin, "max", "Max Muster")
    mid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'max'").fetchone()[0]
    reise(admin, nutzer_id=str(mid))
    admin.post(f"/benutzer/{mid}/loeschen")
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE id = ?", (mid,)).fetchone()[0] == 1
    admin.post(f"/benutzer/{eid}/loeschen")
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE id = ?", (eid,)).fetchone()[0] == 0
    # neues Startpasswort -> Pflichtwechsel
    admin.post(f"/benutzer/{mid}", data={"name": "Max Muster", "rolle": "nutzer", "aktiv": "1",
                                         "passwort": "reset-pw-123", "passwort2": "reset-pw-123"})
    c = app.test_client()
    anmelden(c, "max", "reset-pw-123")
    assert "/profil" in c.get("/").location
    # Protokoll nennt den Benutzer
    assert con.execute("SELECT COUNT(*) FROM protokoll WHERE nutzer = 'admin' AND aktion = 'Benutzer angelegt'").fetchone()[0] == 2


def test_ueber_seite(app):
    admin = admin_einrichten(app)
    s = admin.get("/ueber").get_data(as_text=True)
    for wort in ("Haftungsausschluss", "Keine Steuerberatung", "Flask", "reportlab", "waitress", "pypdf", "pillow",
                 "BSD-3-Clause", "ZPL-2.1", "THIS SOFTWARE IS PROVIDED", "PSF-2.0", "Bitstream Vera",
                 "Copyright © 2026 Stephan Wirth", 'href="https://pauschpilot.de/impressum/"', "Hinweis zu Name und Logo",
                 "möglichst außergerichtliche Klärung", 'id="impressum"',
                 "PolyForm Shield License 1.0.0", "Required Notice: Copyright (c) 2026 Stephan Wirth",
                 "Licensor Line of Business:", "Das ist nicht erlaubt",
                 'id="kontakt"', 'href="https://pauschpilot.de"', "mayday@pauschpilot.de",
                 f"mailto:mayday@pauschpilot.de?subject=PauschPilot%20{VERSION}%3A%20Fehler%20oder%20Wunsch&amp;body=",
                 'href="https://buymeacoffee.com/pauschpilot.de"', "DATEV ist eine Marke der DATEV eG",
                 "Anleitung und die Pauschalen fürs neue Jahr"):
        assert wort in s, wort
    # Die private Anschrift steht nirgends in der App
    assert "Weinbergstr" not in s and "01129" not in s
    # Fußzeile auf jeder Seite, auch vor der Anmeldung
    fuss = app.test_client().get("/anmelden").get_data(as_text=True)
    assert "Zu Risiken und Nebenwirkungen Ihrer Reisekostenabrechnung fragen Sie Ihren Steuerberater." in fuss
    assert "© 2026 Stephan Wirth" in fuss and "im Zweifel den Steuerberater fragen" not in fuss
    assert 'href="https://pauschpilot.de"' in fuss and "Fehler &amp; Wünsche" not in fuss
    assert "Fehler &amp; Wünsche" in admin.get("/ueber").get_data(as_text=True)
    assert "mayday@pauschpilot.de" in admin.get("/hilfe").get_data(as_text=True)


def _alte_datenbank(pfad):
    """Datenbank im Stand von Version 1.6: ein Passwort, Name in den Einstellungen, keine Benutzer."""
    con = sqlite3.connect(pfad)
    con.executescript("""
    CREATE TABLE einstellungen (schluessel TEXT PRIMARY KEY, wert TEXT);
    CREATE TABLE reisen (id INTEGER PRIMARY KEY AUTOINCREMENT, nr TEXT UNIQUE, beginn TEXT NOT NULL, ende TEXT NOT NULL,
      ziel TEXT NOT NULL, land TEXT NOT NULL, anlass TEXT NOT NULL, kunde TEXT NOT NULL DEFAULT '',
      ohne_uebernachtung INTEGER NOT NULL DEFAULT 0, fruehstueck_inkl INTEGER NOT NULL DEFAULT 0,
      laender_tageweise INTEGER NOT NULL DEFAULT 0, km REAL NOT NULL DEFAULT 0, naechte_pauschal INTEGER NOT NULL DEFAULT 0,
      notiz TEXT NOT NULL DEFAULT '', tage_json TEXT NOT NULL DEFAULT '{}', ergebnis_json TEXT, abrechnung_id INTEGER,
      erstellt TEXT, geaendert TEXT, erstattet_am TEXT);
    CREATE TABLE abrechnungen (id INTEGER PRIMARY KEY AUTOINCREMENT, nr TEXT UNIQUE, von TEXT NOT NULL, bis TEXT NOT NULL,
      erstellt TEXT NOT NULL, summe INTEGER NOT NULL DEFAULT 0, anzahl INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'aktiv', storniert TEXT, pdf TEXT, csv TEXT, pdf_storno TEXT, csv_storno TEXT);
    CREATE TABLE protokoll (id INTEGER PRIMARY KEY AUTOINCREMENT, zeit TEXT NOT NULL, aktion TEXT NOT NULL, objekt TEXT, details TEXT);
    """)
    for k, v in (("passwort_hash", generate_password_hash("mein-altes-pw")), ("passwort_version", "3"),
                 ("name", "Erika Mustermann"), ("steuersatz", "42"), ("skr", "04"), ("firma", "Musterfirma GmbH")):
        con.execute("INSERT INTO einstellungen VALUES (?, ?)", (k, v))
    con.execute("INSERT INTO reisen (nr, beginn, ende, ziel, land, anlass) VALUES "
                "('R-2026-001', '2026-02-02T07:00', '2026-02-02T19:00', 'Dresden', 'Deutschland', 'Messe')")
    con.execute("INSERT INTO abrechnungen (nr, von, bis, erstellt) VALUES ('RKA-2026-001', '2026-01-01', '2026-01-31', "
                "'2026-02-01T10:00:00')")
    con.execute("INSERT INTO reisen (nr, beginn, ende, ziel, land, anlass, abrechnung_id, ergebnis_json) VALUES "
                "('R-2026-000', '2026-01-12T07:00', '2026-01-12T19:00', 'Leipzig', 'Deutschland', 'Kunde', 1, "
                "'{\"tage\": [], \"summen\": {\"gesamt\": 1400}, \"warnungen\": []}')")
    con.commit()
    con.close()


def test_migration_von_1_6(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", "BitteAendern")
    daten = tmp_path / "daten"
    daten.mkdir()
    _alte_datenbank(daten / "reisekosten.sqlite")
    app = create_app(str(daten))
    con = db(app)
    n = dict(con.execute("SELECT * FROM nutzer").fetchone())
    assert (n["benutzername"], n["name"], n["rolle"], n["muss_aendern"], n["steuersatz"]) == \
        ("admin", "Erika Mustermann", "unternehmer", 0, "42")
    assert con.execute("SELECT nutzer_id FROM reisen").fetchone()[0] == n["id"]
    assert dict(con.execute("SELECT nr, status FROM reisen").fetchall()) == {"R-2026-001": "entwurf",
                                                                           "R-2026-000": "freigegeben"}
    assert con.execute("SELECT COUNT(*) FROM einstellungen WHERE schluessel IN "
                       "('passwort_hash', 'name', 'steuersatz')").fetchone()[0] == 0
    # SKR 04 -> Mitarbeiterkonten im SKR 04
    assert con.execute("SELECT wert FROM einstellungen WHERE schluessel = 'an_konto_vma'").fetchone()[0] == "6664"
    # Bisheriges Passwort gilt weiter, nun mit Benutzername admin
    c = app.test_client()
    anmelden(c, "admin", "mein-altes-pw")
    s = c.get("/?jahr=2026").get_data(as_text=True)
    assert "Dresden" in s and "Erika Mustermann" in s
    con.close()
    # Wiederherstellen einer alten Sicherung bringt sie ebenfalls auf den neuen Stand
    alt = tmp_path / "alt.sqlite"
    _alte_datenbank(alt)
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.write(alt, "reisekosten.sqlite")
    puffer.seek(0)
    r = c.post("/sicherung/wiederherstellen", data={"datei": (puffer, "sicherung.zip")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM nutzer").fetchone()[0] == 1
    c2 = app.test_client()
    anmelden(c2, "admin", "mein-altes-pw")
    assert c2.get("/").status_code == 200


def test_passwort_zuruecksetzen(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    daten = str(tmp_path / "daten")
    app = create_app(daten)
    admin_einrichten(app)
    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    app = create_app(daten)
    c = app.test_client()
    anmelden(c, "admin", START)
    assert "/profil" in c.get("/").location


def test_api_berechnen_je_person(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    reise(admin, ziel="Berlin")
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10", "ende_zeit": "20:00",
             "ziel": "X", "anlass": "Y", "land": "Deutschland", "tage_json": "{}"}
    eigene = admin.post("/api/berechnen", data=daten).get_json()
    fuer_erika = admin.post("/api/berechnen", data=dict(daten, nutzer_id=str(eid))).get_json()
    assert eigene["summen"]["vma"] == "0,00 €"       # gleicher Tag wie Berlin -> schon berücksichtigt
    assert fuer_erika["summen"]["vma"] == "14,00 €"  # andere Person -> volle Pauschale
    assert re.search(r"R-2026-00\d", " ".join(t for tag in eigene["tage"] for t in tag["hinweise"]))
    # Der Grund steht auch in der Ergebnis-Spalte, mit Link auf die andere Reise
    berlin = con.execute("SELECT id, nr FROM reisen WHERE ziel = 'Berlin'").fetchone()
    assert eigene["verrechnet"] == [{"vor": "10.03.: Pauschale schon bei ",
                                     "mit": [{"nr": berlin["nr"], "url": f"/reise/{berlin['id']}"}],
                                     "nach": " berücksichtigt – bei mehreren Reisen am selben Tag gibt es sie nur einmal."}]
    assert fuer_erika["verrechnet"] == []


def test_alte_reise_mit_anzahl_naechten_wird_zu_haken(app):
    """Reisen aus Version 1.8 und älter: die Anzahl erscheint im Formular als Haken an den ersten Nächten."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tag="2026-03-10", ende_tag="2026-03-13")
    con = db(app)
    con.execute("UPDATE reisen SET naechte_pauschal = 2, tage_json = '{}'")
    con.commit()
    rid = con.execute("SELECT id FROM reisen").fetchone()[0]
    seite = erika.get(f"/reise/{rid}").get_data(as_text=True)
    wert = re.search(r'id="tage_json" value="([^"]*)"', seite).group(1).replace("&#34;", '"').replace("&quot;", '"')
    tage = json.loads(wert)
    assert tage == {"2026-03-10": {"u": True}, "2026-03-11": {"u": True}}
    from rk.dienste import alle_reisen
    with app.test_request_context():
        assert alle_reisen()[0]["ergebnis"]["summen"]["uebernachtung"] == 4000


def test_spalte_nacht_im_formular(app):
    """Nacht-Spalte: für Mitarbeiter immer, für Unternehmer nur ohne Personenauswahl ausgeblendet."""
    admin = admin_einrichten(app)
    assert '"nachtSpalte": false' in admin.get("/reise/neu").get_data(as_text=True)  # Unternehmer allein
    mitarbeiter_anlegen(admin)
    assert '"nachtSpalte": true' in admin.get("/reise/neu").get_data(as_text=True)   # Auswahl vorhanden
    erika = als(app, "erika")
    assert '"nachtSpalte": true' in erika.get("/reise/neu").get_data(as_text=True)


def test_erstattung_unter_abrechnung(app):
    """Reisen: nur Erfassung. Abrechnung: Haken je offener Reise und je freigegebener Abrechnung."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    reise(erika, tag="2026-03-10")
    reise(erika, tag="2026-03-12", ziel="Köln")
    assert "/erstattet" not in admin.get(f"/?jahr=2026&wer={eid}").get_data(as_text=True)   # kein Haken unter Reisen
    assert "/erstattet" not in erika.get("/?jahr=2026").get_data(as_text=True)
    einreichen_und_freigeben(erika, admin, eid)
    seite = admin.get(f"/abrechnung?monat=2026-03&fuer={eid}").get_data(as_text=True)
    assert "Noch nicht vom Firmenkonto erstattet" in seite and "28,00 €" in seite
    assert seite.count("/erstattet") == 2
    # Nutzer sieht den Stand, kann ihn aber nicht ändern
    seite = erika.get("/abrechnung?monat=2026-03").get_data(as_text=True)
    assert "Noch nicht erstattet" in seite and "/erstattet" not in seite
    # Abrechnung erstellen, dann als Ganzes erstattet vermerken
    rid = con.execute("SELECT id FROM reisen WHERE ziel = 'Köln'").fetchone()[0]
    admin.post(f"/reise/{rid}/erstattet", data={"erstattet": "1", "zurueck": f"/abrechnung?fuer={eid}"})
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid)})
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    seite = admin.get(f"/abrechnung?monat=2026-03&fuer={eid}").get_data(as_text=True)
    assert "teilweise" in seite
    assert erika.post(f"/abrechnung/{aid}/erstattet", data={"erstattet": "1"}).status_code == 403
    r = admin.post(f"/abrechnung/{aid}/erstattet", data={"erstattet": "1", "zurueck": f"/abrechnung?fuer={eid}"})
    assert r.status_code == 302 and r.location.startswith(f"/abrechnung?fuer={eid}")
    assert con.execute("SELECT COUNT(*) FROM reisen WHERE erstattet_am IS NULL").fetchone()[0] == 0
    admin.post(f"/abrechnung/{aid}/erstattet", data={"erstattet": "0"})
    assert con.execute("SELECT COUNT(*) FROM reisen WHERE erstattet_am IS NULL").fetchone()[0] == 2
    # fremde Rücksprungziele werden nicht übernommen
    r = admin.post(f"/abrechnung/{aid}/erstattet", data={"erstattet": "1", "zurueck": "//boese.example"})
    assert r.location.startswith("/abrechnung")


def test_personenauswahl_bleibt(app):
    """Die gewählte Person bleibt nach Zurück, Speichern und beim Wechsel zur Abrechnung erhalten."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    reise(admin, ziel="Berlin")
    reise(admin, nutzer_id=str(eid), ziel="Hamburg")
    admin.get(f"/?jahr=2026&wer={eid}")
    seite = admin.get("/?jahr=2026").get_data(as_text=True)          # z. B. über „Reisen“ im Menü
    assert "Hamburg" in seite and "Berlin" not in seite
    assert "Abrechnung für den Steuerberater – Erika Musterfrau" in admin.get("/abrechnung?monat=2026-03").get_data(as_text=True)
    # Speichern einer Reise dieser Person -> zurück in ihre Ansicht
    r = reise(admin, nutzer_id=str(eid), ziel="Bremen")
    assert f"wer={eid}" in r.location
    rid = con.execute("SELECT id FROM reisen WHERE ziel = 'Bremen'").fetchone()[0]
    assert f"wer={eid}" in admin.get(f"/reise/{rid}").get_data(as_text=True)  # Link „Zurück zur Übersicht“
    # Ansicht „Alle Mitarbeiter“ bleibt nach dem Speichern bestehen
    admin.get("/?jahr=2026&wer=mitarbeiter")
    r = reise(admin, nutzer_id=str(eid), ziel="Kiel")
    assert "wer=mitarbeiter" in r.location
    # Auswahl in der Abrechnung gilt auch in der Reiseübersicht
    admin.get("/abrechnung?monat=2026-03&fuer=" + str(con.execute("SELECT id FROM nutzer WHERE benutzername='admin'").fetchone()[0]))
    seite = admin.get("/?jahr=2026").get_data(as_text=True)
    assert "Berlin" in seite and "Hamburg" not in seite


def test_ablauf_mitarbeiter_mit_ampel(app):
    """Entwurf (rot) → festgeschrieben (gelb) → freigegeben (grün) → erstattet; Storno und Kopie."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    con = db(app)

    def status(ziel):
        return con.execute("SELECT status FROM reisen WHERE ziel = ? ORDER BY id DESC", (ziel,)).fetchone()[0]

    def rid(ziel):
        return con.execute("SELECT id FROM reisen WHERE ziel = ? ORDER BY id DESC", (ziel,)).fetchone()[0]

    # Entwurf: ändern und löschen erlaubt
    reise(erika, ziel="Hamburg")
    assert status("Hamburg") == "entwurf" and "ampel-rot" in erika.get("/?jahr=2026").get_data(as_text=True)
    erika.post(f"/reise/{rid('Hamburg')}", data={"beginn_datum": "2026-03-10", "beginn_zeit": "06:00",
                                                  "ende_datum": "2026-03-10", "ende_zeit": "21:00", "ziel": "Hamburg",
                                                  "land": "Deutschland", "anlass": "Messe", "tage_json": "{}"})
    assert con.execute("SELECT anlass FROM reisen WHERE id = ?", (rid("Hamburg"),)).fetchone()[0] == "Messe"
    # Festschreiben: danach weder ändern noch löschen, aber stornieren
    erika.post(f"/reise/{rid('Hamburg')}/festschreiben")
    assert status("Hamburg") == "festgeschrieben"
    seite = erika.get(f"/reise/{rid('Hamburg')}").get_data(as_text=True)
    assert "ampel-gelb" in seite and "Reise löschen" not in seite and "Kopie erstellen" in seite
    erika.post(f"/reise/{rid('Hamburg')}", data={"beginn_datum": "2026-03-10", "beginn_zeit": "06:00",
                                                  "ende_datum": "2026-03-10", "ende_zeit": "21:00", "ziel": "Hamburg",
                                                  "land": "Deutschland", "anlass": "geändert", "tage_json": "{}"})
    erika.post(f"/reise/{rid('Hamburg')}/loeschen")
    assert con.execute("SELECT anlass FROM reisen WHERE id = ?", (rid("Hamburg"),)).fetchone()[0] == "Messe"
    assert erika.post(f"/reise/{rid('Hamburg')}/freigeben").status_code == 403
    erika.post(f"/reise/{rid('Hamburg')}/stornieren", data={"grund": "Datum falsch"})
    assert status("Hamburg") == "storniert"
    # Kopie: gleiche Angaben, neuer Entwurf mit Verweis auf das Original
    original = rid("Hamburg")
    seite = erika.get(f"/reise/neu?kopie={original}").get_data(as_text=True)
    assert "Kopie von Reise" in seite and 'value="Messe"' in seite and 'value="2026-03-10"' in seite
    erika.post("/reise/neu", data={"beginn_datum": "2026-03-11", "beginn_zeit": "06:00", "ende_datum": "2026-03-11",
                                   "ende_zeit": "21:00", "ziel": "Hamburg", "land": "Deutschland", "anlass": "Messe",
                                   "tage_json": "{}", "kopie_von": str(original), "festschreiben": "1"})
    neu = rid("Hamburg")
    assert neu != original and status("Hamburg") == "festgeschrieben"   # „Speichern und festschreiben“
    assert con.execute("SELECT kopie_von FROM reisen WHERE id = ?", (neu,)).fetchone()[0] == original
    # Stornierte Reise bleibt sichtbar, zählt aber nicht
    seite = erika.get("/?jahr=2026").get_data(as_text=True)
    assert "Storniert" in seite and "ampel-aus" in seite
    # Führungskraft: freigeben, Mitarbeiter kann dann nicht mehr stornieren, Erstattung vermerken
    admin.post(f"/reise/{neu}/freigeben")
    assert status("Hamburg") == "freigegeben"
    erika.post(f"/reise/{neu}/stornieren")
    assert status("Hamburg") == "freigegeben"
    admin.post(f"/reise/{neu}/erstattet", data={"erstattet": "1"})
    seite = admin.get(f"/reise/{neu}").get_data(as_text=True)
    assert "ampel-gruen" in seite and "erstattet" in seite
    # Erstattete Reisen lassen sich erst nach Rücknahme des Vermerks stornieren
    admin.post(f"/reise/{neu}/stornieren")
    assert status("Hamburg") == "freigegeben"
    admin.post(f"/reise/{neu}/erstattet", data={"erstattet": "0"})
    admin.post(f"/reise/{neu}/stornieren", data={"grund": "doppelt"})
    z = con.execute("SELECT status, storno_grund, storniert_von FROM reisen WHERE id = ?", (neu,)).fetchone()
    assert tuple(z) == ("storniert", "doppelt", "admin")
    assert "„doppelt“" in erika.get(f"/reise/{neu}").get_data(as_text=True)
    # Protokoll hält jeden Schritt fest
    aktionen = [z[0] for z in con.execute("SELECT aktion FROM protokoll WHERE objekt = (SELECT nr FROM reisen WHERE id = ?)", (neu,))]
    assert {"Reise festgeschrieben", "Reise freigegeben", "Reise storniert"} <= set(aktionen)


def test_unternehmer_eigene_reisen_direkt_abrechnen(app):
    """Eigene Reisen der Unternehmer brauchen keine Freigabe; die Abrechnung schreibt sie fest."""
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    con = db(app)
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    assert tuple(con.execute("SELECT status, abrechnung_id IS NOT NULL FROM reisen").fetchone()) == ("freigegeben", 1)
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    admin.post(f"/abrechnung/{aid}/stornieren")
    assert con.execute("SELECT status FROM reisen").fetchone()[0] == "entwurf"


def test_assistenz_uebernimmt_freigaben(app):
    """Assistenz: gibt Reisen anderer Mitarbeiter frei oder storniert sie – nie die eigenen;
    sieht keine Entwürfe anderer und keine Reisen von Unternehmern; kein DATEV, keine Erstattung."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistent", rolle="assistenz")
    erika, anna = als(app, "erika"), als(app, "anna")
    con = db(app)
    ids = {z[0]: z[1] for z in con.execute("SELECT benutzername, id FROM nutzer")}
    assert con.execute("SELECT rolle FROM nutzer WHERE benutzername = 'anna'").fetchone()[0] == "assistenz"

    def rid(ziel):
        return con.execute("SELECT id FROM reisen WHERE ziel = ? ORDER BY id DESC", (ziel,)).fetchone()[0]

    def status(ziel):
        return con.execute("SELECT status FROM reisen WHERE ziel = ? ORDER BY id DESC", (ziel,)).fetchone()[0]

    reise(erika, ziel="Hamburg")
    reise(erika, ziel="Kiel", tag="2026-03-12")
    reise(erika, ziel="Lübeck", tag="2026-03-14")
    reise(admin, ziel="Berlin")
    reise(anna, ziel="Bremen", tag="2026-03-20")
    # Entwürfe anderer und Reisen von Unternehmern bleiben verborgen
    assert anna.get(f"/reise/{rid('Hamburg')}").status_code == 404
    assert anna.get(f"/reise/{rid('Berlin')}").status_code == 404
    seite = anna.get("/freigabe").get_data(as_text=True)
    assert "Keine Reisen warten auf Freigabe" in seite
    # Erika schreibt fest → Anna sieht die Reisen in ihrer Liste und im Menü-Zähler
    erika.post("/abrechnung/festschreiben", data={"von": "2026-03-01", "bis": "2026-03-31"})
    seite = anna.get("/freigabe").get_data(as_text=True)
    assert "Erika Musterfrau" in seite and "Hamburg" in seite and 'class="zaehler"' in seite
    seite = anna.get(f"/reise/{rid('Hamburg')}").get_data(as_text=True)
    assert "Wartet auf deine Freigabe" in seite and "Zur Erstattung freigeben" in seite
    assert "Kopie erstellen" not in seite and "Als Vorlage für neue Reise nutzen" not in seite
    assert anna.get(f"/reise/neu?kopie={rid('Hamburg')}").get_data(as_text=True).count("Kopie von Reise") == 0
    # … ändern darf sie fremde Reisen nicht, kopieren auch nicht
    anna.post(f"/reise/{rid('Hamburg')}", data={"beginn_datum": "2026-03-10", "beginn_zeit": "06:00",
                                                 "ende_datum": "2026-03-10", "ende_zeit": "21:00", "ziel": "Hamburg",
                                                 "land": "Deutschland", "anlass": "geändert", "tage_json": "{}"})
    assert con.execute("SELECT anlass FROM reisen WHERE id = ?", (rid("Hamburg"),)).fetchone()[0] == "Kundentermin"
    # Freigeben und stornieren mit Grund
    anna.post(f"/reise/{rid('Hamburg')}/freigeben")
    anna.post(f"/reise/{rid('Kiel')}/stornieren", data={"grund": "Kiel war am 13."})
    assert status("Hamburg") == "freigegeben" and status("Kiel") == "storniert"
    assert con.execute("SELECT freigegeben_von FROM reisen WHERE id = ?", (rid("Hamburg"),)).fetchone()[0] == "anna"
    seite = erika.get(f"/reise/{rid('Hamburg')}").get_data(as_text=True)
    assert "Anna Assistent (Assistenz)" in seite
    assert "„Kiel war am 13.“" in erika.get(f"/reise/{rid('Kiel')}").get_data(as_text=True)
    seite = anna.get("/freigabe").get_data(as_text=True)
    offen, _, zuletzt = seite.partition("Zuletzt entschieden")
    assert "Lübeck" in offen and "Hamburg" not in offen and "Kiel" not in offen
    assert "Hamburg" in zuletzt and "Kiel" in zuletzt and "Anna Assistent (Assistenz)" in zuletzt
    # „Alle freigeben“ für eine Person
    anna.post("/abrechnung/freigeben", data={"fuer": str(ids["erika"])})
    assert status("Lübeck") == "freigegeben"
    # Eigene Reisen gibt die Assistenz nie selbst frei – das macht ein Unternehmer
    anna.post(f"/reise/{rid('Bremen')}/festschreiben")
    assert status("Bremen") == "festgeschrieben"
    anna.post(f"/reise/{rid('Bremen')}/freigeben")
    anna.post("/abrechnung/freigeben", data={"fuer": str(ids["anna"])})
    assert status("Bremen") == "festgeschrieben"
    seite = anna.get("/freigabe").get_data(as_text=True)
    assert "Bremen" not in seite and "gibt ein Unternehmer frei" in seite
    assert "Bremen" in admin.get("/freigabe").get_data(as_text=True)
    admin.post(f"/reise/{rid('Bremen')}/freigeben")
    assert status("Bremen") == "freigegeben"
    # Erstattung, Abrechnung, DATEV und Verwaltung bleiben beim Unternehmer
    assert anna.post(f"/reise/{rid('Hamburg')}/erstattet", data={"erstattet": "1"}).status_code == 403
    assert anna.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31",
                                                    "fuer": str(ids["erika"])}).status_code == 403
    for pfad in ("/benutzer", "/einstellungen", "/sicherung", "/pauschalen"):
        assert anna.get(pfad).status_code == 403, pfad
    assert erika.get("/freigabe").status_code == 403
    assert erika.post(f"/reise/{rid('Bremen')}/stornieren").status_code == 404
    # Die Assistenz ist Mitarbeiterin: steuerfreie Erstattung, Mitarbeiterkonten
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(ids["anna"])})
    a = dict(con.execute("SELECT * FROM abrechnungen WHERE nutzer_id = ?", (ids["anna"],)).fetchone())
    assert a["art"] == "mitarbeiter" and {p["konto"] for p in json.loads(a["posten_json"])} == {"4664"}
    # Der Unternehmer sieht die Freigabe-Seite auch und kann Rollen ändern
    admin.post(f"/benutzer/{ids['anna']}", data={"name": "Anna Assistent", "rolle": "nutzer", "aktiv": "1"})
    assert anna.get("/freigabe").status_code == 403


def test_hilfe_je_rolle(app):
    """Hilfe für alle angemeldeten Personen, Abschnitte passend zur Rolle, Beträge aus den Pauschalen."""
    assert app.test_client().get("/hilfe").status_code == 302  # nur angemeldet
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistent", rolle="assistenz")
    erika, anna = als(app, "erika"), als(app, "anna")
    u = admin.get("/hilfe").get_data(as_text=True)
    for wort in ('id="einstellungen"', 'id="pauschalen"', 'id="sicherung"', 'id="freigabe"', "Abrechnung erstellen",
                 "14,00 €", "28,00 €", "5,60 €", "11,20 €", "0,30 €", "DATEV-Storno-Datei", 'id="hilfe-suche"'):
        assert wort in u, wort
    n = erika.get("/hilfe").get_data(as_text=True)
    assert 'id="freigabe"' not in n and 'id="einstellungen"' not in n and 'id="sicherung"' not in n
    assert "Speichern und festschreiben" in n and "Wann bekomme ich mein Geld?" in n and "20,00 €" in n
    a = anna.get("/hilfe").get_data(as_text=True)
    assert 'id="freigabe"' in a and "Deine eigenen Reisen gibt ein Unternehmer frei" in a and 'id="einstellungen"' not in a
    # Link im Kopf und im Konto-Menü
    assert 'href="/hilfe"' in erika.get("/").get_data(as_text=True)


def test_haertung_namen_pauschalen_und_datev(app):
    """Namen mit Sonderzeichen landen nie in JavaScript; fehlerhafte Pauschalen werden nicht gespeichert;
    Zeilenumbrüche erreichen die DATEV-Datei nicht; die Assistenz bekommt keine toten PDF-Links."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistent", rolle="assistenz")
    erika, anna = als(app, "erika"), als(app, "anna")
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    erika.post("/profil", data={"name": "Erika O'Brien');alert(1);//"})
    reise(erika, ziel="Ham\nburg;\"x")
    reise(erika, ziel="Kiel", tag="2026-03-12")
    assert con.execute("SELECT ziel FROM reisen ORDER BY id").fetchone()[0] == 'Ham burg;"x'
    erika.post("/abrechnung/festschreiben", data={"von": "2026-03-01", "bis": "2026-03-31"})
    for seite in (anna.get("/freigabe"), admin.get(f"/abrechnung?monat=2026-03&fuer={eid}")):
        s = seite.get_data(as_text=True)
        assert "Brien" in s and not [m for m in re.findall(r'on\w+="([^"]*)"', s) if "Brien" in m]
        assert 'data-frage="Alle 2 Reisen von Erika O&#39;Brien' in s
    admin.post("/abrechnung/freigeben", data={"fuer": str(eid)})
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid)})
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    csv = admin.get(f"/abrechnung/{aid}/csv").get_data().decode("cp1252")
    assert len(csv.strip().split("\r\n")) == 4 and 'Ham burg;""x' in csv   # Kopf, Spalten, zwei Buchungen
    s = anna.get("/reise/1").get_data(as_text=True)
    assert "Abgerechnet mit RKA-2026-001" in s and f"/abrechnung/{aid}/pdf" not in s
    # Pauschalen: eine ungültige Zeile oder ein fehlendes Inland verhindert das Speichern
    z = [dict(x) for x in con.execute("SELECT * FROM pauschalen WHERE jahr = 2026 "
                                      "ORDER BY land != 'Deutschland', sortierung, land, ort")]
    def formular(**anders):
        d = {"jahr": "2026", "land": [x["land"] for x in z], "ort": [x["ort"] for x in z],
             "voll": [f"{x['voll']:g}".replace(".", ",") for x in z], "teil": [f"{x['teil']:g}".replace(".", ",") for x in z],
             "nacht": [f"{x['nacht']:g}".replace(".", ",") for x in z], "hinweis": [x["hinweis"] for x in z]}
        d.update(anders)
        return d
    anzahl = lambda: con.execute("SELECT COUNT(*) FROM pauschalen WHERE jahr = 2026").fetchone()[0]  # noqa: E731
    vorher = anzahl()
    kaputt = formular(); kaputt["voll"][0] = "28x"
    admin.post("/pauschalen", data=kaputt)
    admin.post("/pauschalen", data=formular(loeschen=["0"]))
    assert anzahl() == vorher
    assert con.execute("SELECT voll FROM pauschalen WHERE jahr = 2026 AND land = 'Deutschland'").fetchone()[0] == 28
    admin.post("/pauschalen", data=formular(loeschen=[str(len(z) - 1)]))
    assert anzahl() == vorher - 1


def test_ohne_instanz_alles_wie_bisher(app):
    """Ohne RK_INSTANZ: kein Band, Titel wie bisher, Cookie „pauschpilot“ (nicht „session“ wie andere Programme)."""
    c = app.test_client()
    seite = c.get("/anmelden").get_data(as_text=True)
    assert "instanz-band" not in seite and "<title>Anmelden – PauschPilot</title>" in seite
    anmelden(c, "admin", START)
    assert c.get_cookie("pauschpilot") is not None and c.get_cookie("session") is None


def test_instanz_zeigt_band_und_trennt_anmeldung(tmp_path, monkeypatch):
    """RK_INSTANZ (z. B. Testsystem): Band oben, Name im Titel, eigener Cookie neben der Hauptinstallation."""
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.delenv("RK_INSTANZ", raising=False)
    haupt = create_app(str(tmp_path / "haupt"))
    monkeypatch.setenv("RK_INSTANZ", "Test")
    test = create_app(str(tmp_path / "test"))
    for a in (haupt, test):
        a.config["TESTING"] = True
    t, h = test.test_client(), haupt.test_client()
    seite = t.get("/anmelden").get_data(as_text=True)
    assert '<p class="instanz-band" role="note"><strong>Test</strong>' in seite
    assert "<title>Test · Anmelden – PauschPilot</title>" in seite
    assert "instanz-band" not in h.get("/anmelden").get_data(as_text=True)
    anmelden(t, "admin", START)
    anmelden(h, "admin", START)
    assert t.get_cookie("pauschpilot-test") is not None and t.get_cookie("pauschpilot") is None
    assert h.get_cookie("pauschpilot") is not None
    # Ein Browser mit beiden Cookies: Jede Installation liest nur ihren eigenen, beide bleiben angemeldet
    t.set_cookie("pauschpilot", h.get_cookie("pauschpilot").value)
    h.set_cookie("pauschpilot-test", t.get_cookie("pauschpilot-test").value)
    assert t.get("/profil").status_code == 200 and h.get("/profil").status_code == 200
    assert t.post("/abmelden").status_code == 302 and h.get("/profil").status_code == 200


def test_instanz_kennung_fuer_cookie():
    assert instanz_kennung("Test") == "test"
    assert instanz_kennung(" Schulung 2/Neu! ") == "schulung-2-neu"
    assert instanz_kennung("!!!") == "instanz"


def test_reise_laenderauswahl_mit_bmf_zuordnungen(app):
    admin = admin_einrichten(app)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert '<option value="Grenada"' in seite and '<option value="Mikronesien"' in seite
    hilfe = admin.get("/hilfe").get_data(as_text=True)
    assert "Satz der Philippinen" in hilfe
