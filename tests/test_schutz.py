"""Schutz vor Anfragen fremder Seiten (CSRF), Abmelden per Knopf, Sicherheits-Header und eine Oberfläche ohne
Inline-Skripte (Voraussetzung für die Content-Security-Policy)."""
import io
import re
import zipfile
from pathlib import Path

from conftest import START
from test_app import admin_einrichten, anmelden, db, reise

VORLAGEN = Path(__file__).parent.parent / "rk" / "templates"


def pruefzeichen(client) -> str:
    with client.session_transaction() as s:
        return s.get("csrf", "")


def anzahl_benutzer(app) -> int:
    return db(app).execute("SELECT COUNT(*) FROM nutzer").fetchone()[0]


def test_ohne_pruefzeichen_wird_nichts_geaendert(app):
    admin = admin_einrichten(app)
    vorher = anzahl_benutzer(app)
    daten = {"benutzername": "boese", "name": "Böse", "rolle": "unternehmer",
             "passwort": "geheim-123456", "passwort2": "geheim-123456"}
    r = admin.post("/benutzer", data=daten, ohne_pruefzeichen=True)
    assert r.status_code == 400 and "Bitte Seite neu laden" in r.get_data(as_text=True)
    r = admin.post("/benutzer", data=dict(daten, csrf="falsch"), ohne_pruefzeichen=True)
    assert r.status_code == 400
    assert anzahl_benutzer(app) == vorher
    # Mit dem richtigen Prüfzeichen geht es
    admin.post("/benutzer", data=dict(daten, csrf=pruefzeichen(admin)), ohne_pruefzeichen=True)
    assert anzahl_benutzer(app) == vorher + 1


def test_fremde_seite_auf_gleicher_adresse_wird_abgelehnt(app):
    """Der Angriff aus dem Review: eine Seite auf derselben IP, anderer Port (für den Browser „same-site“)."""
    admin = admin_einrichten(app)
    vorher = anzahl_benutzer(app)
    daten = {"benutzername": "boese", "name": "Böse", "rolle": "unternehmer",
             "passwort": "geheim-123456", "passwort2": "geheim-123456"}
    for herkunft in ("same-site", "cross-site"):
        r = admin.post("/benutzer", data=daten, headers={"Sec-Fetch-Site": herkunft})
        assert r.status_code == 400, herkunft
    assert anzahl_benutzer(app) == vorher
    admin.post("/benutzer", data=daten, headers={"Sec-Fetch-Site": "same-origin"})
    assert anzahl_benutzer(app) == vorher + 1


def test_wiederherstellung_ohne_pruefzeichen_abgelehnt(app):
    admin = admin_einrichten(app)
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.writestr("reisekosten.sqlite", b"kaputt")
    puffer.seek(0)
    r = admin.post("/sicherung/wiederherstellen", data={"datei": (puffer, "s.zip")},
                   content_type="multipart/form-data", ohne_pruefzeichen=True)
    assert r.status_code == 400
    assert not list(Path(app.config["DATEN"]).glob("vor_wiederherstellung_*.zip"))


def test_anmeldung_braucht_pruefzeichen(app):
    admin_einrichten(app)
    c = app.test_client()
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": "admin-geheim-1"}, ohne_pruefzeichen=True)
    assert r.status_code == 400
    assert c.get("/").status_code == 302  # nicht angemeldet


def test_api_mit_header_und_fehler_als_json(app):
    admin = admin_einrichten(app)
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10", "ende_zeit": "20:00",
             "land": "Deutschland", "tage_json": "{}"}
    r = admin.post("/api/berechnen", data=daten, ohne_pruefzeichen=True)
    assert r.status_code == 400 and r.get_json()["ok"] is False
    r = admin.post("/api/berechnen", data=daten, headers={"X-CSRF-Token": pruefzeichen(admin)}, ohne_pruefzeichen=True)
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_abmelden_nur_per_knopf(app):
    admin = admin_einrichten(app)
    assert admin.get("/abmelden").status_code == 302
    assert admin.get("/profil").status_code == 200          # ein Link meldet nicht ab
    admin.post("/abmelden", ohne_pruefzeichen=True)
    assert admin.get("/profil").status_code == 200          # ohne Prüfzeichen auch nicht
    admin.post("/abmelden")
    assert admin.get("/profil").status_code == 302


def test_sicherheits_header(app):
    admin = admin_einrichten(app)
    r = admin.get("/reise/neu")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp.split("style-src")[0]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "same-origin"
    assert 'name="csrf-token"' in r.get_data(as_text=True)
    # PDF bekommt keine CSP, damit der PDF-Betrachter des Browsers funktioniert
    reise(admin)
    pdf = admin.get("/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31")
    assert pdf.mimetype == "application/pdf" and "Content-Security-Policy" not in pdf.headers


def test_svg_logo_in_sandbox(app):
    admin = admin_einrichten(app)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
    admin.post("/einstellungen", data={"logo_kopf": "eigen", "logo_kopf_datei": (io.BytesIO(svg), "logo.svg")},
               content_type="multipart/form-data")
    r = admin.get("/logo/kopf")
    assert r.status_code == 200
    assert "sandbox" in r.headers["Content-Security-Policy"]
    assert "form-action 'none'" in r.headers["Content-Security-Policy"]


def test_vorlagen_ohne_inline_skripte():
    for datei in VORLAGEN.glob("*.html"):
        text = datei.read_text(encoding="utf-8")
        assert not re.search(r"\son(submit|click|change|input|load|focus|blur|key\w+|mouse\w+)\s*=", text), datei.name
        for tag in re.findall(r"<script\b[^>]*>", text):
            assert "src=" in tag or 'type="application/json"' in tag, (datei.name, tag)
        assert "javascript:" not in text, datei.name


def test_jedes_postformular_hat_pruefzeichen():
    for datei in VORLAGEN.glob("*.html"):
        text = datei.read_text(encoding="utf-8")
        for m in re.finditer(r'<form\b[^>]*?method="post"[^>]*>', text, re.S):
            assert text[m.end():m.end() + 20].startswith("{{ csrf_feld() }}"), (datei.name, m.group(0)[:80])


def test_alle_seiten_laufen_mit_pruefzeichen(app):
    """Die üblichen Abläufe (Anmeldung, Reise, Abrechnung) funktionieren mit dem Prüfzeichen wie bisher."""
    c = app.test_client()
    seite = c.get("/anmelden").get_data(as_text=True)
    feld = re.search(r'name="csrf" value="([^"]+)"', seite).group(1)
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": START, "csrf": feld}, ohne_pruefzeichen=True)
    assert r.status_code == 302
    # Nach der Anmeldung gibt es ein neues Prüfzeichen (die Sitzung wird erneuert)
    assert pruefzeichen(c) != feld or not pruefzeichen(c)
    anmelden(app.test_client(), "admin", START)
