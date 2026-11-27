"""Anmeldungen auf dem Server (Abmelden wirkt auch für kopierte Cookies) und HTTPS-Betrieb (RK_HTTPS)."""
import hashlib
import io
import re
import sqlite3
import zipfile
from datetime import datetime, timedelta

from conftest import START
from rk import create_app
from test_app import admin_einrichten, als, anmelden, db, mitarbeiter_anlegen


def kopie(app, client):
    """Zweiter Browser mit einer Kopie des Anmelde-Cookies – z. B. auf einem fremden Rechner zurückgelassen."""
    name = app.config["SESSION_COOKIE_NAME"]
    andere = app.test_client()
    andere.set_cookie(name, client.get_cookie(name).value)
    return andere


def anzahl(app, uid=None) -> int:
    con = db(app)
    if uid is None:
        return con.execute("SELECT COUNT(*) FROM sitzungen").fetchone()[0]
    return con.execute("SELECT COUNT(*) FROM sitzungen WHERE nutzer_id = ?", (uid,)).fetchone()[0]


def nutzer_id(app, benutzername) -> int:
    return db(app).execute("SELECT id FROM nutzer WHERE benutzername = ?", (benutzername,)).fetchone()[0]


def test_abmelden_macht_auch_kopien_des_cookies_ungueltig(app):
    """Review A5/E: Bisher galt eine vorher kopierte Cookie-Kopie nach dem Abmelden bis zu 30 Tage weiter."""
    admin = admin_einrichten(app)
    dieb = kopie(app, admin)
    assert dieb.get("/profil").status_code == 200
    assert admin.post("/abmelden").location.startswith("/anmelden")
    assert dieb.get("/profil").status_code == 302
    assert anzahl(app) == 0


def test_kennzeichen_nur_als_pruefsumme_und_ablauf(app):
    admin = admin_einrichten(app)
    zweiter = app.test_client()
    anmelden(zweiter, "admin", "admin-geheim-1")
    assert anzahl(app) == 2
    with zweiter.session_transaction() as s:
        token = s["sid"]
    kennung = hashlib.sha256(token.encode()).hexdigest()
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM sitzungen WHERE kennung = ?", (token,)).fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM sitzungen WHERE kennung = ?", (kennung,)).fetchone()[0] == 1
    # 30 Tage nicht benutzt: abgelaufen und weg
    con.execute("UPDATE sitzungen SET zuletzt = '2000-01-01T00:00:00' WHERE kennung = ?", (kennung,))
    con.commit()
    assert zweiter.get("/profil").status_code == 302
    assert admin.get("/profil").status_code == 200 and anzahl(app) == 1
    # Benutzung frischt „zuletzt“ auf (höchstens alle 10 Minuten)
    vor_einer_stunde = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    con.execute("UPDATE sitzungen SET zuletzt = ?", (vor_einer_stunde,))
    con.commit()
    admin.get("/profil")
    assert db(app).execute("SELECT zuletzt FROM sitzungen").fetchone()[0] > vor_einer_stunde


def test_hoechstens_20_anmeldungen_je_person(app):
    admin_einrichten(app)
    for _ in range(23):
        anmelden(app.test_client(), "admin", "admin-geheim-1")
    assert anzahl(app) == 20


def test_alte_anmeldung_ohne_kennzeichen_gilt_nicht(app):
    """Nach dem Update melden sich alle einmal neu an: Ein Cookie mit nur Konto und Passwortstand reicht nicht."""
    admin = admin_einrichten(app)
    with admin.session_transaction() as s:
        s.pop("sid")
    assert admin.get("/profil").status_code == 302


def test_auf_allen_anderen_geraeten_abmelden(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    handy = app.test_client()
    anmelden(handy, "erika", "eigenes-pw-123")
    assert "noch auf 1 anderen Gerät oder Browser angemeldet" in erika.get("/profil").get_data(as_text=True)
    r = erika.post("/abmelden/andere")
    assert r.location.endswith("/profil#anmeldungen")
    assert "Du bist jetzt überall sonst abgemeldet." in erika.get("/profil").get_data(as_text=True)
    assert handy.get("/profil").status_code == 302
    assert erika.get("/profil").status_code == 200 and admin.get("/profil").status_code == 200
    seite = erika.get("/profil").get_data(as_text=True)
    assert "Du bist nur hier angemeldet." in seite
    assert re.search(r"<button class=\"knopf\" type=\"submit\" disabled>Auf allen anderen Geräten abmelden", seite)
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Auf anderen Geräten abgemeldet' "
                           "AND objekt = 'erika'").fetchone()[0] == 1


def test_passwortwechsel_und_deaktivieren_beenden_anmeldungen(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    handy = app.test_client()
    anmelden(handy, "erika", "eigenes-pw-123")
    uid = nutzer_id(app, "erika")
    assert anzahl(app, uid) == 2
    erika.post("/passwort", data={"alt": "eigenes-pw-123", "neu": "noch-ein-pw-1", "neu2": "noch-ein-pw-1"})
    assert erika.get("/profil").status_code == 200 and handy.get("/profil").status_code == 302
    assert anzahl(app, uid) == 1
    admin.post(f"/benutzer/{uid}", data={"name": "Erika Musterfrau", "rolle": "nutzer"})  # ohne „aktiv“
    assert anzahl(app, uid) == 0 and erika.get("/profil").status_code == 302
    assert admin.get("/profil").status_code == 200


def test_wiederherstellung_leert_die_anmeldungen(app, tmp_path):
    admin = admin_einrichten(app)
    inhalt = admin.get("/sicherung/herunterladen").data
    pfad = tmp_path / "s.sqlite"
    pfad.write_bytes(zipfile.ZipFile(io.BytesIO(inhalt)).read("reisekosten.sqlite"))
    assert sqlite3.connect(pfad).execute("SELECT COUNT(*) FROM sitzungen").fetchone()[0] == 1
    admin.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(inhalt), "s.zip")},
               content_type="multipart/form-data")
    assert anzahl(app) == 0


# ---------------------------------------------------------------- RK_HTTPS
def https_app(tmp_path, monkeypatch, proxy=""):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_HTTPS", "ja")
    monkeypatch.setenv("RK_PROXY", proxy)
    app = create_app(str(tmp_path / "daten"))
    app.config["TESTING"] = True
    return app


def test_https_cookie_und_hsts(tmp_path, monkeypatch):
    """Review A6: Unter HTTPS sicheres Cookie mit eigenem Namen (__Host-…), dazu HSTS."""
    app = https_app(tmp_path, monkeypatch)
    assert app.config["SESSION_COOKIE_NAME"] == "__Host-pauschpilot" and app.config["SESSION_COOKIE_SECURE"]
    c = app.test_client()
    r = c.get("/anmelden", base_url="https://localhost")
    assert r.headers["Strict-Transport-Security"] == "max-age=31536000"
    token = re.search(r'name="csrf" value="([^"]+)"', r.get_data(as_text=True)).group(1)
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": START, "csrf": token},
               base_url="https://localhost", headers={"Origin": "https://localhost"}, ohne_pruefzeichen=True)
    assert r.status_code == 302
    cookie = r.headers["Set-Cookie"]
    assert cookie.startswith("__Host-pauschpilot=")
    for teil in ("Secure", "HttpOnly", "Path=/", "SameSite=Lax"):
        assert teil in cookie, teil
    assert "Domain=" not in cookie
    assert c.get("/profil", base_url="https://localhost").status_code == 200
    # Über http (ohne Proxy-Angabe) kein HSTS – das gehört nur zu verschlüsselten Antworten
    assert "Strict-Transport-Security" not in app.test_client().get("/anmelden").headers


def test_https_aufruf_ueber_http_wird_erklaert(tmp_path, monkeypatch):
    """Ruft jemand trotz RK_HTTPS über http:// auf, erklärt PauschPilot das, statt nur „Seite neu laden“ zu sagen."""
    app = https_app(tmp_path, monkeypatch)
    c = app.test_client()
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": START},
               headers={"Origin": "http://192.0.2.10:8091"})
    text = r.get_data(as_text=True)
    assert r.status_code == 400 and "Bitte über HTTPS aufrufen" in text and "https://-Adresse" in text
    assert anzahl(app) == 0
    # Hinter einem Proxy mit RK_PROXY erkennt PauschPilot http:// schon auf der Anmeldeseite
    app = https_app(tmp_path / "zwei", monkeypatch, proxy="1")
    seite = app.test_client().get("/anmelden", headers={"X-Forwarded-Proto": "http"}).get_data(as_text=True)
    assert "PauschPilot ist auf HTTPS eingestellt" in seite
    seite = app.test_client().get("/anmelden", headers={"X-Forwarded-Proto": "https"}).get_data(as_text=True)
    assert "PauschPilot ist auf HTTPS eingestellt" not in seite


def test_ohne_https_wie_bisher(app):
    assert app.config["SESSION_COOKIE_NAME"] == "pauschpilot" and not app.config["SESSION_COOKIE_SECURE"]
    r = app.test_client().get("/anmelden", base_url="https://localhost")
    assert "Strict-Transport-Security" not in r.headers
