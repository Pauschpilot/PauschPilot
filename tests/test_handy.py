"""PauschPilot am Handy: Helfer im Browser (Service Worker) unter /sw.js, Seite „Keine Verbindung“, Name auf dem
Startbildschirm und Knopf „Rechnung fotografieren“ bei Bewirtungsbelegen."""
import re

import pytest

from rk import VERSION, lokal
from test_app import admin_einrichten

PORT = 8091


def zwischenspeicher_adressen(text: str) -> list[str]:
    """Alle Adressen, die der Helfer im Browser zwischenspeichert (OFFLINE und AUSSEHEN in rk/static/sw.js)."""
    offline = re.search(r'const OFFLINE = "([^"]+)";', text).group(1)
    aussehen = re.findall(r'"([^"]+)"', re.search(r"const AUSSEHEN = \[(.*?)\];", text).group(1))
    return [offline] + aussehen


def test_helfer_ohne_anmeldung_und_mit_version(app):
    r = app.test_client().get("/sw.js")
    text = r.get_data(as_text=True)
    assert r.status_code == 200 and r.mimetype == "text/javascript"
    assert r.headers["Cache-Control"] == "no-cache"  # neue Version kommt gleich an
    assert "__VERSION__" not in text and f'"pauschpilot-{VERSION}"' in text
    assert f"/static/style.css?v={VERSION}" in text  # dieselbe Adresse wie in base.html und offline.html


def test_helfer_speichert_nur_die_seite_keine_verbindung(app):
    """Keine Reisen, Belege oder Namen auf dem Handy: nur /offline und das Aussehen dieser Seite."""
    text = app.test_client().get("/sw.js").get_data(as_text=True)
    adressen = zwischenspeicher_adressen(text)
    assert adressen[0] == "/offline"
    assert all(a.startswith("/static/") for a in adressen[1:])
    assert text.count("caches.open(") == 1 and text.count(".put(") == 0  # nur beim Installieren, sonst nichts dazu
    assert 'anfrage.method !== "GET"' in text  # Formulare und Uploads gehen unverändert an den Server


def test_alles_aus_dem_zwischenspeicher_ist_ohne_anmeldung_erreichbar(app):
    """Sonst schlägt das Einrichten des Helfers im Browser fehl (er lädt alles ohne Anmeldung)."""
    c = app.test_client()
    for adresse in zwischenspeicher_adressen(c.get("/sw.js").get_data(as_text=True)):
        r = c.get(adresse)
        assert r.status_code == 200, adresse


def test_seite_keine_verbindung(app):
    c = app.test_client()
    r = c.get("/offline")
    seite = r.get_data(as_text=True)
    assert r.status_code == 200 and "Keine Verbindung" in seite and "Noch einmal versuchen" in seite
    assert "Content-Security-Policy" in r.headers and "<script" not in seite
    assert "csrf-token" not in seite and "Set-Cookie" not in r.headers  # keine Sitzung, nichts Persönliches
    # Die Seite nutzt genau das, was der Helfer im Browser zwischenspeichert
    for adresse in zwischenspeicher_adressen(c.get("/sw.js").get_data(as_text=True))[1:]:
        assert f'"{adresse}"' in seite, adresse


def test_seite_keine_verbindung_ohne_namen_und_firma(app):
    c = admin_einrichten(app)
    c.post("/einstellungen", data={"firma": "Muster Messtechnik GmbH"})
    assert "Muster Messtechnik" in c.get("/").get_data(as_text=True)  # sonst stehen Name und Firma in jeder Seite
    seite = c.get("/offline").get_data(as_text=True)
    assert "Max Admin" not in seite and "Muster Messtechnik" not in seite and "Abmelden" not in seite


def test_auf_dem_server_meldet_jede_seite_den_helfer_an(app):
    c = admin_einrichten(app)
    for pfad in ("/", "/hilfe", "/bewirtung/neu"):
        seite = c.get(pfad).get_data(as_text=True)
        assert '<body data-sw="/sw.js"' in seite, pfad   # danach ggf. data-ansicht-url (App auf dem Home-Bildschirm)
    anmeldung = app.test_client().get("/anmelden").get_data(as_text=True)
    assert 'data-sw="/sw.js"' in anmeldung
    assert '<meta name="apple-mobile-web-app-title" content="PauschPilot">' in anmeldung


def test_name_auf_dem_startbildschirm_mit_testsystem(tmp_path, monkeypatch):
    from conftest import START
    from rk import create_app
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_INSTANZ", "Test")
    anwendung = create_app(str(tmp_path / "daten"))
    seite = anwendung.test_client().get("/anmelden").get_data(as_text=True)
    assert '<meta name="apple-mobile-web-app-title" content="PauschPilot Test">' in seite


@pytest.mark.parametrize("windows_app", [False, True])
def test_auf_einem_pc_kein_helfer(app, windows_app):
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    schluessel = lokal.einrichten(app, PORT, windows_app=windows_app)
    c = app.test_client()
    c.post(f"/start/{schluessel}", data={"name": "Max Mustermann"})
    for pfad in ("/", "/hilfe"):
        seite = c.get(pfad).get_data(as_text=True)
        assert "data-sw" not in seite, pfad
    hilfe = c.get("/hilfe").get_data(as_text=True)
    assert 'id="handy"' not in hilfe and 'href="#handy"' not in hilfe


def test_hilfe_am_handy(app):
    c = admin_einrichten(app)
    hilfe = c.get("/hilfe").get_data(as_text=True)
    assert 'id="handy"' in hilfe and 'href="#handy"' in hilfe
    assert "Zum Home-Bildschirm" in hilfe and "Zum Startbildschirm hinzufügen" in hilfe
    assert "https://-Adresse" in hilfe  # Hinweis zur Einrichtung für Unternehmer


def test_registrierung_nur_ueber_sichere_verbindung(app):
    """Browser erlauben den Helfer nur über https:// (oder auf demselben Rechner); app.js fragt das vorher ab."""
    js = app.test_client().get("/static/app.js").get_data(as_text=True)
    assert "window.isSecureContext" in js and "navigator.serviceWorker.register(adresse)" in js


def test_kamera_knopf_bei_bewirtungsbelegen(app):
    c = admin_einrichten(app)
    seite = c.get("/bewirtung/neu").get_data(as_text=True)
    assert "Rechnung fotografieren" in seite
    knopf = re.search(r'<input type="file" name="dateien"[^>]*capture="environment"[^>]*>', seite)
    assert knopf and "data-kamera" in knopf.group(0) and "multiple" not in knopf.group(0)
    assert 'accept="image/jpeg,image/png"' in knopf.group(0)
    # die normale Auswahl für Fotos und PDFs bleibt
    assert re.search(r'<input type="file" name="dateien" multiple accept="image/jpeg,image/png,application/pdf', seite)
