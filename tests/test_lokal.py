"""Betrieb auf einem einzelnen PC (Windows-App oder start_lokal.py): Start-Link mit Ersteinrichtung, nur Anfragen an 127.0.0.1,
Datenordner, Erkennung einer schon laufenden Sitzung und Wahl eines freien Ports."""
import http.server
import json
import socket
import threading
from pathlib import Path

import pytest

import start_lokal
from rk import db as rkdb
from rk import lokal
from werkzeug.security import generate_password_hash

from test_app import admin_einrichten, anmelden, db

PORT = 8091


@pytest.fixture()
def lokal_app(app):
    """PauschPilot wie mit start_lokal.py gestartet; liefert (app, schlüssel des Start-Links).
    SERVER_NAME sorgt nur dafür, dass der Test-Client 127.0.0.1:8091 aufruft – wie der Browser auf dem PC."""
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    return app, lokal.einrichten(app, PORT)


def pc(app):
    """Test-Client, der wie der Browser auf diesem PC http://127.0.0.1:8091 aufruft (siehe lokal_app)."""
    return app.test_client()


def einrichten(client, schluessel, name="Max Mustermann"):
    return client.post(f"/start/{schluessel}", data={"name": name})


# ---------------------------------------------------------------- Start-Link: Anmeldung ohne Passwort

def test_erster_start_fragt_nur_nach_dem_namen(lokal_app):
    app, schluessel = lokal_app
    c = pc(app)
    r = c.get(f"/start/{schluessel}")
    seite = r.get_data(as_text=True)
    assert r.status_code == 200 and "Willkommen bei PauschPilot" in seite
    assert 'type="password"' not in seite and "Ein Passwort brauchst du nicht" in seite
    r = einrichten(c, schluessel)
    assert r.status_code == 302 and r.location == "/einstellungen"
    assert c.get("/einstellungen").status_code == 200  # gleich angemeldet
    n = db(app).execute("SELECT * FROM nutzer WHERE benutzername = 'admin'").fetchone()
    assert n["passwort_hash"] is None and not n["muss_aendern"] and n["name"] == "Max Mustermann"


def test_start_link_meldet_admin_ohne_passwort_an(lokal_app):
    app, schluessel = lokal_app
    einrichten(pc(app), schluessel)
    c = pc(app)
    assert c.get("/").status_code == 302  # ohne Start-Link: zur Anmeldung
    r = c.get(f"/start/{schluessel}")
    assert r.status_code == 302 and r.location == "/"
    assert c.get("/").status_code == 200
    assert c.get("/profil").status_code == 200  # kein Zwang, ein Passwort festzulegen
    # Ein weiteres POST (z. B. doppelt abgeschickt) ändert den Namen nicht mehr
    assert einrichten(pc(app), schluessel, name="Erika").status_code == 302
    assert db(app).execute("SELECT name FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] == "Max Mustermann"
    # Mit dem Startpasswort (zufällig, kennt niemand) oder einem geratenen Passwort geht es nicht
    assert anmelden(pc(app), "admin", "mein-passwort-1").status_code == 200


def test_start_link_ohne_zwei_faktor_code_und_nach_reset(lokal_app):
    """Auch mit Zwei-Faktor-Anmeldung oder nach einem Reset (muss_aendern) meldet der Start-Link direkt an."""
    app, schluessel = lokal_app
    einrichten(pc(app), schluessel)
    con = db(app)
    con.execute("UPDATE nutzer SET otp_seit = '2026-01-01', otp_geheimnis = 'JBSWY3DPEHPK3PXP' WHERE benutzername = 'admin'")
    con.commit()
    c = pc(app)
    assert c.get(f"/start/{schluessel}").location == "/" and c.get("/").status_code == 200
    rkdb.passwort_zuruecksetzen(app)
    c = pc(app)
    assert c.get(f"/start/{schluessel}").location == "/"
    assert c.get("/").status_code == 200
    assert not db(app).execute("SELECT muss_aendern FROM nutzer WHERE benutzername = 'admin'").fetchone()[0]


def test_wer_angemeldet_ist_bleibt_angemeldet(lokal_app):
    """Ist schon jemand anderes angemeldet (z. B. eine Assistenz am selben PC), wechselt der Start-Link nicht zu admin."""
    app, schluessel = lokal_app
    c = pc(app)
    einrichten(c, schluessel)
    # Benutzer anlegen geht auf einem PC nicht mehr – z. B. aus einer älteren Version mit ZIP übernommen
    con = db(app)
    con.execute("INSERT INTO nutzer (benutzername, name, rolle, passwort_hash, muss_aendern, erstellt) "
                "VALUES ('erika', 'Erika Muster', 'assistenz', ?, 0, '2026-01-01')",
                (generate_password_hash("erstes-pw-123"),))
    con.commit()
    erika = pc(app)
    assert anmelden(erika, "erika", "erstes-pw-123").status_code == 302
    r = erika.get(f"/start/{schluessel}")
    assert r.status_code == 302 and r.location == "/"
    uid = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    with erika.session_transaction() as sitzung:
        assert sitzung["uid"] == uid


@pytest.mark.parametrize("felder, meldung", [
    ({"name": ""}, "deinen Namen"),
    ({"name": "   "}, "deinen Namen"),
])
def test_ersteinrichtung_prueft_den_namen(lokal_app, felder, meldung):
    app, schluessel = lokal_app
    r = pc(app).post(f"/start/{schluessel}", data=felder)
    assert r.status_code == 200
    assert meldung in r.get_data(as_text=True)
    assert db(app).execute("SELECT letzte_anmeldung FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is None


def test_falscher_schluessel_gibt_es_nicht(lokal_app):
    app, schluessel = lokal_app
    c = pc(app)
    assert c.get("/start/falsch").status_code == 404
    assert einrichten(c, "falsch").status_code == 404
    assert c.get("/").status_code == 302  # nicht angemeldet


def test_auf_dem_server_gibt_es_keinen_start_link(app):
    c = app.test_client()
    assert c.get("/start/irgendwas").status_code == 404


def test_start_link_gilt_nicht_fuer_deaktiviertes_admin_konto(lokal_app):
    app, schluessel = lokal_app
    con = db(app)
    con.execute("UPDATE nutzer SET aktiv = 0 WHERE benutzername = 'admin'")
    con.commit()
    assert pc(app).get(f"/start/{schluessel}").status_code == 302


# ---------------------------------------------------------------- Nur dieser PC

@pytest.mark.parametrize("host", ["evil.example", "evil.example:8091", "127.0.0.1", "127.0.0.1:8092",
                                  "192.0.2.10:8091", ""])
def test_nur_anfragen_an_127_0_0_1_mit_richtigem_port(lokal_app, host):
    app, _ = lokal_app
    r = app.test_client().get("/health", headers={"Host": host})
    assert r.status_code == 400
    assert "nur an diesem PC" in r.get_data(as_text=True)


@pytest.mark.parametrize("host", ["127.0.0.1:8091", "localhost:8091", "LOCALHOST:8091"])
def test_anfragen_an_diesen_pc_gehen_durch(lokal_app, host):
    app, _ = lokal_app
    r = app.test_client().get("/health", headers={"Host": host})
    assert r.status_code == 200 and r.get_data() == b"ok"


def test_eigenes_cookie_und_texte_fuer_diesen_pc(lokal_app):
    app, schluessel = lokal_app
    c = pc(app)
    r = c.get("/anmelden")
    seite = r.get_data(as_text=True)
    assert 'value=""' in seite and "brauchst du kein Passwort" in seite and "start_lokal.py" in seite
    assert any(k.startswith("pauschpilot-lokal=") for k in r.headers.getlist("Set-Cookie"))
    einrichten(c, schluessel)
    for pfad in ("/profil", "/hilfe", "/sicherung", "/ueber"):
        text = c.get(pfad).get_data(as_text=True)
        assert "docker-compose" not in text, pfad
    assert app.config["DATEN"] in c.get("/hilfe").get_data(as_text=True)


@pytest.mark.parametrize("windows_app", [False, True])
def test_auf_einem_pc_nur_fuer_dich(app, windows_app):
    """Ohne Server gibt es nur „admin“: keine Benutzerverwaltung, kein Abmelden, keine Mitarbeiter-Auswertung."""
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    schluessel = lokal.einrichten(app, PORT, windows_app=windows_app)
    c = pc(app)
    einrichten(c, schluessel)
    seite = c.get("/").get_data(as_text=True)
    assert "Benutzer<small>" not in seite and ">Abmelden</button>" not in seite
    assert "Profil und Passwort" not in seite and "Systemeinstellungen" in seite
    assert ">Freigabe" not in seite
    for pfad in ("/benutzer", "/benutzer/1", "/freigabe"):
        assert c.get(pfad).status_code == 404
    assert c.post("/benutzer/1/loeschen").status_code == 404
    statistik = c.get("/statistik?ansicht=mitarbeiter").get_data(as_text=True)
    assert "ansicht=mitarbeiter" not in statistik and "Benutzer anlegen" not in statistik
    hilfe = c.get("/hilfe").get_data(as_text=True)
    assert 'id="rollen"' not in hilfe and "Benutzer verwalten" not in hilfe and "Passwort ändern:" not in hilfe
    assert 'id="freigabe"' not in hilfe and "Unter <strong>Freigabe</strong>" not in hilfe
    assert c.get("/abrechnung").status_code == 200  # eigene Reisen brauchen keine Freigabe – die Abrechnung reicht
    assert "Nur für dich" in hilfe and "Mein Handy ist weg" not in hilfe
    profil = c.get("/profil").get_data(as_text=True)
    assert "Auf allen anderen Geräten abmelden" not in profil and "Anmeldung auf diesem PC" in profil


def test_auf_dem_server_bleibt_alles(app):
    c = admin_einrichten(app)
    seite = c.get("/").get_data(as_text=True)
    assert "Benutzer<small>" in seite and ">Abmelden</button>" in seite and "Profil und Passwort" in seite
    assert c.get("/benutzer").status_code == 200 and c.get("/freigabe").status_code == 200
    assert ">Freigabe" in seite
    assert "ansicht=mitarbeiter" in c.get("/statistik").get_data(as_text=True)
    hilfe = c.get("/hilfe").get_data(as_text=True)
    assert 'id="rollen"' in hilfe and "Passwort ändern:" in hilfe and "Nur für dich" not in hilfe


def test_auf_dem_server_bleiben_die_texte(app):
    c = admin_einrichten(app)
    assert "docker-compose" in c.get("/sicherung").get_data(as_text=True)
    assert "PauschPilot auf diesem PC" not in c.get("/hilfe").get_data(as_text=True)
    assert 'value=""' in app.test_client().get("/anmelden").get_data(as_text=True)


# ---------------------------------------------------------------- Starter (start_lokal.py)

def test_datenordner():
    assert start_lokal.datenordner({"RK_DATEN": "/x/y"}, "nt") == Path("/x/y")
    assert start_lokal.datenordner({"LOCALAPPDATA": r"C:\Users\max\AppData\Local"}, "nt") == \
        Path(r"C:\Users\max\AppData\Local") / "PauschPilot"
    assert start_lokal.datenordner({"XDG_DATA_HOME": "/home/max/.daten"}, "posix") == Path("/home/max/.daten/PauschPilot")
    assert start_lokal.datenordner({}, "posix") == Path.home() / ".local" / "share" / "PauschPilot"


def test_vorbereiten_ohne_bekanntes_startpasswort(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT_ZURUECKSETZEN", "ja")
    monkeypatch.setenv("RK_PASSWORT", "BitteAendern")
    start_lokal.vorbereiten(tmp_path)
    import os
    assert os.environ["RK_DATEN"] == str(tmp_path)
    assert len(os.environ["RK_PASSWORT"]) >= 32 and os.environ["RK_PASSWORT"] != "BitteAendern"
    assert "RK_PASSWORT_ZURUECKSETZEN" not in os.environ


class _Gesund(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        antwort = b"ok" if self.path == "/health" else b"nein"
        self.send_response(200)
        self.send_header("Content-Length", str(len(antwort)))
        self.end_headers()
        self.wfile.write(antwort)

    def log_message(self, *args):
        pass


@pytest.fixture()
def laufende_sitzung(tmp_path):
    """Ein Webserver, der wie ein laufendes PauschPilot auf /health mit „ok“ antwortet."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Gesund)
    faden = threading.Thread(target=server.serve_forever, daemon=True)
    faden.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_laeuft_schon(tmp_path, laufende_sitzung):
    assert start_lokal.laeuft_schon(tmp_path) is None  # kein Merker
    start_lokal.merker_schreiben(tmp_path, laufende_sitzung, "abc")
    assert start_lokal.laeuft_schon(tmp_path) == f"http://127.0.0.1:{laufende_sitzung}/start/abc"


def test_alter_merker_ohne_laufende_sitzung(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        frei = s.getsockname()[1]
    start_lokal.merker_schreiben(tmp_path, frei, "abc")
    assert start_lokal.laeuft_schon(tmp_path) is None
    (tmp_path / start_lokal.MERKER).write_text("kaputt", encoding="utf-8")
    assert start_lokal.laeuft_schon(tmp_path) is None


def test_merker_entfernt_nur_den_eigenen(tmp_path):
    start_lokal.merker_schreiben(tmp_path, 8091, "eigener")
    start_lokal.merker_entfernen(tmp_path, "anderer")
    assert json.loads((tmp_path / start_lokal.MERKER).read_text(encoding="utf-8"))["schluessel"] == "eigener"
    start_lokal.merker_entfernen(tmp_path, "eigener")
    assert not (tmp_path / start_lokal.MERKER).exists()
    start_lokal.merker_entfernen(tmp_path, "eigener")  # fehlt schon: kein Fehler


def test_zweiter_start_oeffnet_nur_den_browser(tmp_path, monkeypatch, laufende_sitzung, capsys):
    monkeypatch.setenv("RK_DATEN", str(tmp_path))
    geoeffnet = []
    monkeypatch.setattr(start_lokal.webbrowser, "open", geoeffnet.append)
    start_lokal.merker_schreiben(tmp_path, laufende_sitzung, "abc")
    assert start_lokal.main([]) == 0
    assert geoeffnet == [f"http://127.0.0.1:{laufende_sitzung}/start/abc"]
    assert "läuft schon" in capsys.readouterr().out


def test_freier_port_wird_gesucht(app):
    with socket.socket() as belegt:
        belegt.bind(("127.0.0.1", 0))
        belegt.listen()
        port = belegt.getsockname()[1]
        server, gewaehlt = start_lokal.server_anlegen(app, erster=port, versuche=5)
        try:
            assert server is not None and port < gewaehlt < port + 5
        finally:
            server.close()


def test_kein_freier_port(app):
    with socket.socket() as belegt:
        belegt.bind(("127.0.0.1", 0))
        belegt.listen()
        port = belegt.getsockname()[1]
        assert start_lokal.server_anlegen(app, erster=port, versuche=1) == (None, None)
