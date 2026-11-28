"""Betrieb auf einem einzelnen PC (Windows-Paket): Start-Link mit Ersteinrichtung, nur Anfragen an 127.0.0.1,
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
from test_app import admin_einrichten, anmelden, db

PORT = 8091


@pytest.fixture()
def lokal_app(app):
    """PauschPilot wie im Windows-Paket; liefert (app, schlüssel des Start-Links).
    SERVER_NAME sorgt nur dafür, dass der Test-Client 127.0.0.1:8091 aufruft – wie der Browser auf dem PC."""
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    return app, lokal.einrichten(app, PORT)


def pc(app):
    """Test-Client, der wie der Browser auf diesem PC http://127.0.0.1:8091 aufruft (siehe lokal_app)."""
    return app.test_client()


def einrichten(client, schluessel, name="Max Mustermann", neu="mein-passwort-1", neu2=None):
    return client.post(f"/start/{schluessel}", data={"name": name, "neu": neu, "neu2": neu if neu2 is None else neu2})


# ---------------------------------------------------------------- Start-Link und Ersteinrichtung

def test_start_link_fragt_beim_ersten_start_nach_passwort(lokal_app):
    app, schluessel = lokal_app
    c = pc(app)
    r = c.get(f"/start/{schluessel}")
    assert r.status_code == 200
    assert "Willkommen bei PauschPilot" in r.get_data(as_text=True)
    r = einrichten(c, schluessel)
    assert r.status_code == 302 and r.location == "/einstellungen"
    assert c.get("/einstellungen").status_code == 200  # gleich angemeldet
    n = db(app).execute("SELECT * FROM nutzer WHERE benutzername = 'admin'").fetchone()
    assert n["passwort_hash"] and not n["muss_aendern"] and n["name"] == "Max Mustermann"
    # Danach gilt das neue Passwort ganz normal
    c2 = pc(app)
    assert anmelden(c2, "admin", "mein-passwort-1").status_code == 302
    assert c2.get("/").status_code == 200


def test_start_link_nach_der_einrichtung_nur_noch_weiterleitung(lokal_app):
    app, schluessel = lokal_app
    einrichten(pc(app), schluessel)
    c = pc(app)
    r = c.get(f"/start/{schluessel}")
    assert r.status_code == 302 and r.location == "/"
    assert c.get("/").status_code == 302  # nicht angemeldet: zur Anmeldung
    r = einrichten(c, schluessel, neu="fremdes-passwort-1")
    assert r.status_code == 302 and r.location == "/"
    assert anmelden(pc(app), "admin", "fremdes-passwort-1").status_code == 200  # Passwort unverändert


@pytest.mark.parametrize("felder, meldung", [
    ({"name": ""}, "deinen Namen"),
    ({"neu": "kurz"}, "mindestens 8 Zeichen"),
    ({"neu2": "anderes-passwort"}, "stimmen nicht überein"),
])
def test_ersteinrichtung_prueft_eingaben(lokal_app, felder, meldung):
    app, schluessel = lokal_app
    r = einrichten(pc(app), schluessel, **felder)
    assert r.status_code == 200
    assert meldung in r.get_data(as_text=True)
    assert db(app).execute("SELECT passwort_hash FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is None


def test_falscher_schluessel_gibt_es_nicht(lokal_app):
    app, schluessel = lokal_app
    c = pc(app)
    assert c.get("/start/falsch").status_code == 404
    assert einrichten(c, "falsch").status_code == 404
    assert db(app).execute("SELECT passwort_hash FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] is None


def test_auf_dem_server_gibt_es_keinen_start_link(app):
    c = app.test_client()
    assert c.get("/start/irgendwas").status_code == 404


def test_passwort_zuruecksetzen_fuehrt_wieder_zur_einrichtung(lokal_app):
    app, schluessel = lokal_app
    einrichten(pc(app), schluessel)
    rkdb.passwort_zuruecksetzen(app)
    c = pc(app)
    assert "Willkommen bei PauschPilot" in c.get(f"/start/{schluessel}").get_data(as_text=True)
    assert einrichten(c, schluessel, neu="neues-passwort-2").location == "/einstellungen"
    assert anmelden(pc(app), "admin", "neues-passwort-2").status_code == 302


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
    assert 'value="admin"' in seite and "Passwort zuruecksetzen" in seite
    assert any(k.startswith("pauschpilot-lokal=") for k in r.headers.getlist("Set-Cookie"))
    einrichten(c, schluessel)
    for pfad in ("/profil", "/hilfe", "/sicherung", "/ueber"):
        text = c.get(pfad).get_data(as_text=True)
        assert "docker-compose" not in text, pfad
    assert app.config["DATEN"] in c.get("/hilfe").get_data(as_text=True)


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
    # Zurücksetzen nur, wenn PauschPilot nicht läuft
    assert start_lokal.main(["--passwort-zuruecksetzen", "--ohne-browser"]) == 1
    assert "zuerst das PauschPilot-Fenster schließen" in capsys.readouterr().out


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
