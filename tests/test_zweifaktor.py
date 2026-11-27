"""Zwei-Faktor-Anmeldung (TOTP): Codes, Einrichten, Anmelden, Notfallcodes, Sperre und Zurücksetzen."""
import base64
import re

import pytest

from conftest import START
from rk import create_app, zweifaktor
from test_app import admin_einrichten, als, anmelden, db, mitarbeiter_anlegen

RFC_GEHEIMNIS = base64.b32encode(b"12345678901234567890").decode()


@pytest.fixture(autouse=True)
def ohne_wartezeit(monkeypatch):
    """Falsche Eingaben bremsen in der App eine Sekunde – in den Tests nicht."""
    monkeypatch.setattr("rk.views.time.sleep", lambda _s: None)


def uhr(monkeypatch, schritt):
    """Stellt die Uhr der Code-Prüfung auf einen festen Zeitschritt."""
    monkeypatch.setattr(zweifaktor, "schritt_jetzt", lambda _z=None: schritt)


def einschalten(c, monkeypatch, schritt=1000, passwort="admin-geheim-1"):
    c.get("/profil/zwei-faktor")
    with c.session_transaction() as s:
        geheimnis = s["zf_neu"]["geheimnis"]
    uhr(monkeypatch, schritt)
    r = c.post("/profil/zwei-faktor", data={"code": zweifaktor.code_fuer(geheimnis, schritt), "passwort": passwort})
    codes = re.findall(r"<code>([a-z2-9]{5}-[a-z2-9]{5})</code>", r.get_data(as_text=True))
    return geheimnis, codes


def test_codes_nach_rfc_6238():
    # Prüfwerte aus RFC 6238 (SHA-1), jeweils die letzten sechs Stellen
    for sekunden, erwartet in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
        assert zweifaktor.code_fuer(RFC_GEHEIMNIS, zweifaktor.schritt_jetzt(sekunden)) == erwartet


def test_code_pruefung_toleranz_und_nur_einmal():
    g = zweifaktor.neues_geheimnis()
    assert len(g) == 32 and zweifaktor.geheimnis_lesbar(g).count(" ") == 7
    t = 1_800_000_000
    s = zweifaktor.schritt_jetzt(t)
    assert zweifaktor.pruefe_code(g, zweifaktor.code_fuer(g, s), 0, t) == s
    assert zweifaktor.pruefe_code(g, zweifaktor.code_fuer(g, s - 1), 0, t) == s - 1      # 30 s Uhrabweichung
    assert zweifaktor.pruefe_code(g, zweifaktor.code_fuer(g, s - 2), 0, t) is None       # zu alt
    assert zweifaktor.pruefe_code(g, zweifaktor.code_fuer(g, s), s, t) is None           # schon benutzt
    code = zweifaktor.code_fuer(g, s)
    assert zweifaktor.pruefe_code(g, f"{code[:3]} {code[3:]}", 0, t) == s                # mit Leerzeichen
    assert zweifaktor.pruefe_code(g, "abcdef", 0, t) is None


def test_wiederherstellungscodes():
    codes = zweifaktor.neue_wiederherstellungscodes()
    assert len(codes) == 10 and len(set(codes)) == 10
    assert all(re.fullmatch(r"[a-z2-9]{5}-[a-z2-9]{5}", c) for c in codes)
    hashes = [zweifaktor.code_hash(c) for c in codes]
    assert zweifaktor.pruefe_wiederherstellung(codes[3].upper().replace("-", " "), hashes) == 3
    assert zweifaktor.pruefe_wiederherstellung("aaaaa-aaaaa", hashes) is None


def test_qr_code_als_svg():
    adresse = zweifaktor.otpauth_adresse("JBSWY3DPEHPK3PXP", "erika", "PauschPilot Test")
    assert adresse.startswith("otpauth://totp/PauschPilot%20Test:erika?secret=JBSWY3DPEHPK3PXP&issuer=PauschPilot%20Test")
    svg = zweifaktor.qr_svg(adresse)
    assert svg.startswith("<svg") and "<path d=\"M" in svg


def test_einrichten_anmelden_und_ausschalten(app, monkeypatch):
    c = admin_einrichten(app)
    assert "Zwei-Faktor-Anmeldung einrichten" in c.get("/profil").get_data(as_text=True)
    seite = c.get("/profil/zwei-faktor").get_data(as_text=True)
    assert "<svg" in seite and "Schlüssel" in seite
    # Falscher Code oder falsches Passwort: bleibt aus
    with c.session_transaction() as s:
        geheimnis = s["zf_neu"]["geheimnis"]
    uhr(monkeypatch, 1000)
    c.post("/profil/zwei-faktor", data={"code": "000000", "passwort": "admin-geheim-1"})
    c.post("/profil/zwei-faktor", data={"code": zweifaktor.code_fuer(geheimnis, 1000), "passwort": "falsch"})
    con = db(app)
    assert con.execute("SELECT otp_seit FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is None
    # Richtig: eingeschaltet, zehn Codes werden einmal angezeigt, nur als Hash gespeichert
    geheimnis2, codes = einschalten(c, monkeypatch)
    assert geheimnis2 == geheimnis and len(codes) == 10
    z = con.execute("SELECT otp_seit, otp_geheimnis, otp_codes FROM nutzer WHERE benutzername = 'admin'").fetchone()
    assert z[0] and z[1] == geheimnis and codes[0] not in z[2]
    assert c.get("/").status_code == 200                       # diese Sitzung bleibt angemeldet
    assert "eingeschaltet" in c.get("/profil").get_data(as_text=True)
    assert "2FA" in c.get("/benutzer").get_data(as_text=True)

    # Anmelden: Passwort allein reicht nicht mehr
    c2 = app.test_client()
    r = anmelden(c2, "admin", "admin-geheim-1")
    assert r.status_code == 302 and r.location.endswith("/anmelden/code")
    assert c2.get("/").status_code == 302                      # noch nicht angemeldet (und zurück zum Anfang)
    anmelden(c2, "admin", "admin-geheim-1")
    uhr(monkeypatch, 1010)
    r = c2.post("/anmelden/code", data={"code": "123456"})
    assert "Der Code stimmt nicht" in r.get_data(as_text=True)
    r = c2.post("/anmelden/code", data={"code": zweifaktor.code_fuer(geheimnis, 1010)})
    assert r.status_code == 302 and c2.get("/").status_code == 200
    # Derselbe Code gilt nicht ein zweites Mal
    c3 = app.test_client()
    anmelden(c3, "admin", "admin-geheim-1")
    c3.post("/anmelden/code", data={"code": zweifaktor.code_fuer(geheimnis, 1010)})
    assert c3.get("/").status_code == 302

    # Wiederherstellungscode: einmal gültig, mit Hinweis
    c4 = app.test_client()
    anmelden(c4, "admin", "admin-geheim-1")
    r = c4.post("/anmelden/code", data={"code": codes[0]}, follow_redirects=True)
    assert "noch 9 übrig" in r.get_data(as_text=True)
    c5 = app.test_client()
    anmelden(c5, "admin", "admin-geheim-1")
    c5.post("/anmelden/code", data={"code": codes[0]})
    assert c5.get("/").status_code == 302

    # Neue Codes und Ausschalten nur mit Passwort und Code
    uhr(monkeypatch, 1020)
    r = c.post("/profil/zwei-faktor/aendern", data={"aktion": "codes", "passwort": "admin-geheim-1",
                                                     "code": zweifaktor.code_fuer(geheimnis, 1020)})
    neue = re.findall(r"<code>([a-z2-9]{5}-[a-z2-9]{5})</code>", r.get_data(as_text=True))
    assert len(neue) == 10 and codes[1] not in neue
    c.post("/profil/zwei-faktor/aendern", data={"aktion": "aus", "passwort": "falsch", "code": neue[0]})
    assert con.execute("SELECT otp_seit FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is not None
    c.post("/profil/zwei-faktor/aendern", data={"aktion": "aus", "passwort": "admin-geheim-1", "code": neue[0]})
    assert con.execute("SELECT otp_seit, otp_geheimnis FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is None
    c6 = app.test_client()
    anmelden(c6, "admin", "admin-geheim-1")
    assert c6.get("/").status_code == 200


def test_andere_geraete_werden_beim_einschalten_abgemeldet(app, monkeypatch):
    c = admin_einrichten(app)
    anderes = app.test_client()
    anmelden(anderes, "admin", "admin-geheim-1")
    assert anderes.get("/").status_code == 200
    einschalten(c, monkeypatch)
    assert anderes.get("/").status_code == 302 and c.get("/").status_code == 200


def test_sperre_nach_zu_vielen_falschen_codes(app, monkeypatch):
    c = admin_einrichten(app)
    geheimnis, _codes = einschalten(c, monkeypatch)
    c2 = app.test_client()
    anmelden(c2, "admin", "admin-geheim-1")
    for _ in range(zweifaktor.MAX_FEHLER):
        c2.post("/anmelden/code", data={"code": "000000"})
    uhr(monkeypatch, 1010)
    r = c2.post("/anmelden/code", data={"code": zweifaktor.code_fuer(geheimnis, 1010)})
    assert "Zu viele falsche Codes" in r.get_data(as_text=True) and c2.get("/").status_code == 302
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion LIKE 'Zwei-Faktor-Code gesperrt%'").fetchone()[0] == 1
    # Nach Ablauf der Sperre geht es wieder
    db_con = db(app)
    db_con.execute("UPDATE nutzer SET otp_sperre = '2000-01-01T00:00:00' WHERE benutzername = 'admin'")
    db_con.commit()
    anmelden(c2, "admin", "admin-geheim-1")
    c2.post("/anmelden/code", data={"code": zweifaktor.code_fuer(geheimnis, 1010)})
    assert c2.get("/").status_code == 200


def test_zweiter_schritt_nur_kurz_nach_dem_passwort(app, monkeypatch):
    c = admin_einrichten(app)
    einschalten(c, monkeypatch)
    c2 = app.test_client()
    r = c2.get("/anmelden/code")
    assert r.status_code == 302 and "/anmelden" in r.location
    anmelden(c2, "admin", "admin-geheim-1")
    with c2.session_transaction() as s:
        s["zf_zeit"] -= 10 * 60
    r = c2.post("/anmelden/code", data={"code": "123456"})
    assert r.status_code == 302 and r.location.endswith("/anmelden")


def test_unternehmer_setzt_zwei_faktor_zurueck(app, monkeypatch):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    einschalten(erika, monkeypatch, passwort="eigenes-pw-123")
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    assert "Zwei-Faktor-Anmeldung zurücksetzen" in admin.get(f"/benutzer/{eid}").get_data(as_text=True)
    admin.post(f"/benutzer/{eid}", data={"name": "Erika Musterfrau", "rolle": "nutzer", "aktiv": "1",
                                         "otp_zuruecksetzen": "1"})
    assert con.execute("SELECT otp_seit FROM nutzer WHERE id = ?", (eid,)).fetchone()[0] is None
    assert erika.get("/").status_code == 302                    # überall abgemeldet
    c = app.test_client()
    anmelden(c, "erika", "eigenes-pw-123")
    assert c.get("/").status_code == 200
    assert con.execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Benutzer geändert' "
                       "AND details LIKE '%zwei_faktor%'").fetchone()[0] == 1


def test_notfall_zuruecksetzen_schaltet_zwei_faktor_aus(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.delenv("RK_PASSWORT_ZURUECKSETZEN", raising=False)
    monkeypatch.delenv("RK_INSTANZ", raising=False)
    daten = str(tmp_path / "daten")
    app = create_app(daten)
    c = admin_einrichten(app)
    einschalten(c, monkeypatch)
    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    app = create_app(daten)
    c = app.test_client()
    r = anmelden(c, "admin", START)
    assert "/anmelden/code" not in (r.location or "")
    assert "/profil" in c.get("/").location


def test_passwortfelder_haben_augensymbol(app):
    seite = app.test_client().get("/anmelden").get_data(as_text=True)
    assert 'type="password"' in seite and "/static/app.js" in seite
    skript = app.test_client().get("/static/app.js").get_data(as_text=True)
    assert "Passwort anzeigen" in skript and "pw-auge" in skript


def test_zurueck_zur_code_seite_meldet_nicht_ab(app, monkeypatch):
    c = admin_einrichten(app)
    geheimnis, _codes = einschalten(c, monkeypatch)
    c2 = app.test_client()
    anmelden(c2, "admin", "admin-geheim-1")
    uhr(monkeypatch, 1010)
    c2.post("/anmelden/code", data={"code": zweifaktor.code_fuer(geheimnis, 1010)})
    r = c2.get("/anmelden/code")
    assert r.status_code == 302 and c2.get("/").status_code == 200
