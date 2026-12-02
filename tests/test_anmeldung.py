"""Absicherung der Anmeldung: Rücksprung nur innerhalb der App, Startpasswort, einmaliger Notfall-Reset,
Sperre nach zu vielen Fehlversuchen."""
import pytest

from conftest import START
from rk import create_app, sperre
from rk.views import sicheres_ziel
from test_app import admin_einrichten, anmelden, db

FREMD = ["/%09/evil.example", "/%0A/evil.example", "/%0D%0A/evil.example", "/%5Cevil.example",
         "/%5C%5Cevil.example", "//evil.example", "///evil.example", "https://evil.example", "evil.example",
         "javascript:alert(1)"]


@pytest.fixture()
def uhr(app):
    """Steuerbare Uhr für die Sperre."""
    zeit = [1_000_000.0]
    app.extensions["pauschpilot_bremse"] = sperre.Bremse(uhr=lambda: zeit[0])
    return zeit


def angemeldet(client) -> bool:
    return client.get("/").status_code == 200


# ---------------------------------------------------------------- Rücksprung nach der Anmeldung (A2)

@pytest.mark.parametrize("ziel", FREMD)
def test_anmeldung_leitet_nie_auf_fremde_seite(app, ziel):
    admin_einrichten(app)
    r = app.test_client().post(f"/anmelden?weiter={ziel}", data={"benutzername": "admin",
                                                                 "passwort": "admin-geheim-1"})
    assert r.status_code == 302
    assert r.location == "/"


def test_anmeldung_springt_zur_gewuenschten_seite(app):
    admin_einrichten(app)
    r = app.test_client().post("/anmelden?weiter=/abrechnung%3Fmonat%3D2026-03",
                               data={"benutzername": "admin", "passwort": "admin-geheim-1"})
    assert r.location == "/abrechnung?monat=2026-03"


def test_sicheres_ziel():
    for ziel in ("/\t/x", "/\n/x", "/\\x", "//x", "https://x", "x", "", None, "/\x7f/x"):
        assert sicheres_ziel(ziel, "/start") == "/start"
    assert sicheres_ziel("/reise/5?von=liste", "/") == "/reise/5?von=liste"


# ---------------------------------------------------------------- Startpasswort (A3)

@pytest.mark.parametrize("startpasswort", ["", "admin", "BitteAendern", "kurz-123"])
def test_bekanntes_oder_kurzes_startpasswort_wird_abgelehnt(tmp_path, monkeypatch, startpasswort):
    monkeypatch.setenv("RK_PASSWORT", startpasswort)
    app = create_app(str(tmp_path / "daten"))
    c = app.test_client()
    r = anmelden(c, "admin", startpasswort or "admin")
    assert "Startpasswort ist zu einfach" in r.get_data(as_text=True)
    assert not angemeldet(c)


def test_unsicheres_startpasswort_stoert_eingerichtete_konten_nicht(tmp_path, monkeypatch):
    """Wer sein eigenes Passwort schon hat, merkt von der Regel nichts."""
    monkeypatch.setenv("RK_PASSWORT", START)
    daten = str(tmp_path / "daten")
    admin_einrichten(create_app(daten))
    monkeypatch.setenv("RK_PASSWORT", "BitteAendern")
    c = create_app(daten).test_client()
    anmelden(c, "admin", "admin-geheim-1")
    assert angemeldet(c)


# ---------------------------------------------------------------- Notfall-Reset nur einmal (A3)

def test_notfall_reset_wirkt_nur_einmal(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    daten = str(tmp_path / "daten")
    admin_einrichten(create_app(daten))

    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    c = create_app(daten).test_client()
    anmelden(c, "admin", START)
    c.post("/passwort", data={"alt": START, "neu": "neues-geheim-22", "neu2": "neues-geheim-22"})
    assert angemeldet(c)
    assert "RK_PASSWORT_ZURUECKSETZEN ist noch aktiv" in c.get("/").get_data(as_text=True)

    # Neustart mit stehengebliebener Zeile: kein zweiter Reset, das neue Passwort gilt weiter
    app = create_app(daten)
    c = app.test_client()
    anmelden(c, "admin", START)
    assert not angemeldet(c)
    anmelden(c, "admin", "neues-geheim-22")
    assert angemeldet(c)
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion LIKE 'Admin-Passwort zurückgesetzt%'"
                           ).fetchone()[0] == 1

    # Zeile entfernt: Band weg, Merkdatei weg – danach wirkt ein erneuter Reset wieder
    monkeypatch.delenv("RK_PASSWORT_ZURUECKSETZEN")
    c = create_app(daten).test_client()
    anmelden(c, "admin", "neues-geheim-22")
    assert "RK_PASSWORT_ZURUECKSETZEN ist noch aktiv" not in c.get("/").get_data(as_text=True)
    assert not (tmp_path / "daten" / ".passwort_zurueckgesetzt").exists()
    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    c = create_app(daten).test_client()
    anmelden(c, "admin", START)
    assert "/profil" in c.get("/").location


def test_notfall_band_nur_fuer_unternehmer(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    daten = str(tmp_path / "daten")
    admin = admin_einrichten(create_app(daten))
    admin.post("/benutzer", data={"benutzername": "erika", "name": "Erika Musterfrau", "rolle": "nutzer",
                                  "passwort": "erstes-pw-123", "passwort2": "erstes-pw-123"})
    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    c = create_app(daten).test_client()
    anmelden(c, "erika", "erstes-pw-123")
    c.post("/passwort", data={"alt": "erstes-pw-123", "neu": "eigenes-pw-123", "neu2": "eigenes-pw-123"})
    assert "RK_PASSWORT_ZURUECKSETZEN" not in c.get("/").get_data(as_text=True)


# ---------------------------------------------------------------- Sperre nach Fehlversuchen (A4)

def test_sperre_nach_fuenf_fehlversuchen(app, uhr):
    admin_einrichten(app)
    c = app.test_client()
    for _ in range(sperre.MAX_KONTO - 1):
        r = anmelden(c, "admin", "falsch")
        assert r.status_code == 200 and "stimmt nicht" in r.get_data(as_text=True)
    r = anmelden(c, "admin", "falsch")
    assert r.status_code == 429 and "Zu viele Fehlversuche" in r.get_data(as_text=True)
    # Auch das richtige Passwort hilft während der Sperre nicht
    r = anmelden(c, "admin", "admin-geheim-1")
    assert r.status_code == 429 and not angemeldet(c)
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Anmeldung gesperrt (zu viele "
                           "Fehlversuche)' AND objekt = 'admin'").fetchone()[0] == 1
    # Von einem anderen Rechner aus geht es weiter
    andere = app.test_client()
    andere.post("/anmelden", data={"benutzername": "admin", "passwort": "admin-geheim-1"},
                environ_base={"REMOTE_ADDR": "10.0.0.2"})
    assert andere.get("/", environ_base={"REMOTE_ADDR": "10.0.0.2"}).status_code == 200
    # Nach einer Minute ist die erste Sperre vorbei
    uhr[0] += sperre.SPERRE_START + 1
    anmelden(c, "admin", "admin-geheim-1")
    assert angemeldet(c)


def test_sperre_wird_laenger(app, uhr):
    admin_einrichten(app)
    c = app.test_client()
    for _ in range(sperre.MAX_KONTO):
        anmelden(c, "admin", "falsch")
    uhr[0] += sperre.SPERRE_START + 1
    assert anmelden(c, "admin", "falsch").status_code == 429      # 6. Fehlversuch: jetzt zwei Minuten
    uhr[0] += sperre.SPERRE_START + 1
    assert anmelden(c, "admin", "admin-geheim-1").status_code == 429
    uhr[0] += sperre.SPERRE_START
    anmelden(c, "admin", "admin-geheim-1")
    assert angemeldet(c)


def test_sperre_je_adresse_ueber_alle_benutzernamen(app, uhr):
    admin_einrichten(app)
    c = app.test_client()
    for i in range(sperre.MAX_ADRESSE):
        anmelden(c, f"gibt-es-nicht-{i}", "falsch")
    assert anmelden(c, "admin", "admin-geheim-1").status_code == 429
    andere = app.test_client()
    andere.post("/anmelden", data={"benutzername": "admin", "passwort": "admin-geheim-1"},
                environ_base={"REMOTE_ADDR": "10.0.0.3"})
    assert andere.get("/", environ_base={"REMOTE_ADDR": "10.0.0.3"}).status_code == 200


def test_fehlversuch_haelt_die_app_nicht_auf(app, monkeypatch):
    """Früher hat jeder Fehlversuch den Bearbeiter eine Sekunde schlafen lassen – das blockierte alle."""
    def kein_schlaf(_s):
        raise AssertionError("time.sleep bei der Anmeldung")
    monkeypatch.setattr("rk.views.time.sleep", kein_schlaf)
    admin_einrichten(app)
    assert "stimmt nicht" in anmelden(app.test_client(), "admin", "falsch").get_data(as_text=True)


def test_erfolgreiche_anmeldung_setzt_zaehler_zurueck(app, uhr):
    admin_einrichten(app)
    c = app.test_client()
    for _ in range(sperre.MAX_KONTO - 1):
        anmelden(c, "admin", "falsch")
    anmelden(c, "admin", "admin-geheim-1")
    assert angemeldet(c)
    c = app.test_client()
    for _ in range(sperre.MAX_KONTO - 1):
        assert anmelden(c, "admin", "falsch").status_code == 200


def test_ohne_rk_proxy_zaehlt_x_forwarded_for_nicht(app, uhr):
    """Ohne RK_PROXY lässt sich die Sperre nicht mit einer vorgetäuschten Adresse umgehen."""
    admin_einrichten(app)
    c = app.test_client()
    for i in range(sperre.MAX_KONTO):
        c.post("/anmelden", data={"benutzername": "admin", "passwort": "falsch"},
               headers={"X-Forwarded-For": f"198.51.100.{i}"})
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": "admin-geheim-1"},
               headers={"X-Forwarded-For": "198.51.100.99"})
    assert r.status_code == 429


def test_mit_rk_proxy_gilt_die_adresse_des_rechners(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_PROXY", "1")
    app = create_app(str(tmp_path / "daten"))
    admin_einrichten(app)
    c = app.test_client()
    for _ in range(sperre.MAX_KONTO):
        c.post("/anmelden", data={"benutzername": "admin", "passwort": "falsch"},
               headers={"X-Forwarded-For": "203.0.113.5"})
    r = c.post("/anmelden", data={"benutzername": "admin", "passwort": "admin-geheim-1"},
               headers={"X-Forwarded-For": "203.0.113.6"})
    assert r.status_code == 302


def test_bremse_vergisst_nach_einem_tag():
    zeit = [0.0]
    b = sperre.Bremse(uhr=lambda: zeit[0])
    for _ in range(sperre.MAX_KONTO - 1):
        assert b.fehlversuch("admin", "1.2.3.4") is None
    zeit[0] += sperre.VERGESSEN + 1
    assert b.fehlversuch("admin", "1.2.3.4") is None
    assert b.gesperrt_bis("ADMIN", "1.2.3.4") is None


@pytest.mark.parametrize("adresse, zaehlt_als", [
    ("192.0.2.7", "192.0.2.7"), ("::ffff:192.0.2.7", "192.0.2.7"), ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
    ("2001:db8:1:2::1", "2001:db8:1:2::/64"), ("fe80::1%eth0", "fe80::/64"), ("::1", "::/64"), ("?", "?"), ("", "")])
def test_ipv6_zaehlt_als_netz(adresse, zaehlt_als):
    assert sperre.zaehladresse(adresse) == zaehlt_als


def test_wechselnde_ipv6_adressen_aus_einem_netz_werden_gebremst():
    """Durchsicht 1.20.0, Befund 8: Mit einer neuen Adresse je Versuch griff die Bremse nie."""
    b = sperre.Bremse(uhr=lambda: 1000.0)
    for i in range(sperre.MAX_KONTO):
        assert b.gesperrt_bis("erika", f"2001:db8:1:2::{i + 1:x}") is None
        b.fehlversuch("erika", f"2001:db8:1:2::{i + 1:x}")
    assert b.gesperrt_bis("erika", "2001:db8:1:2:ffff::99") is not None   # andere Adresse, selbes Netz
    assert b.gesperrt_bis("erika", "2001:db8:1:3::1") is None             # anderes Netz: nicht betroffen
    assert b.gesperrt_bis("erika", "192.0.2.7") is None
    b.erfolg("erika", "2001:db8:1:2::abcd")                               # Erfolg aus dem Netz setzt zurück
    assert b.gesperrt_bis("erika", "2001:db8:1:2::1") is None
