"""Betrieb hinter einem Reverse Proxy (RK_PROXY) – über den echten Webserver Waitress mit den Einstellungen aus
run.py. Der Test-Client geht an Waitress vorbei und hätte nicht bemerkt, dass Waitress die Proxy-Angaben löscht."""
import http.client
import threading
from contextlib import contextmanager

from flask import request
from waitress import create_server

from conftest import START
from rk import create_app, server_optionen


def proxy_app(tmp_path, monkeypatch, proxy="", https=""):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_PROXY", proxy)
    monkeypatch.setenv("RK_HTTPS", https)
    app = create_app(str(tmp_path / "daten"))
    gesehen = []
    # Merkt sich, was bei PauschPilot ankommt: Adresse des Rechners, http/https, X-Forwarded-For
    app.after_request(lambda antwort: gesehen.append(
        (request.remote_addr, request.scheme, request.headers.get("X-Forwarded-For"))) or antwort)
    return app, gesehen


@contextmanager
def waitress(app):
    """Startet Waitress wie run.py (nur auf 127.0.0.1 und einem freien Port) und liefert eine Abfrage-Funktion."""
    server = create_server(app, host="127.0.0.1", port=0, **server_optionen(app))
    faden = threading.Thread(target=server.run, daemon=True)
    faden.start()

    def abfrage(pfad, **kopf):
        verbindung = http.client.HTTPConnection("127.0.0.1", server.effective_port, timeout=10)
        try:
            verbindung.request("GET", pfad, headers={k.replace("_", "-"): v for k, v in kopf.items()})
            antwort = verbindung.getresponse()
            return antwort, antwort.read().decode("utf-8")
        finally:
            verbindung.close()
    try:
        yield abfrage
    finally:
        server.close()
        faden.join(timeout=5)


def test_mit_rk_proxy_kommt_https_beim_programm_an(tmp_path, monkeypatch):
    """Fehlermeldung zu 1.18.0: Über https zeigte die Anmeldeseite den Hinweis „nur über HTTPS“, und HSTS fehlte."""
    app, _ = proxy_app(tmp_path, monkeypatch, proxy="1", https="ja")
    with waitress(app) as abfrage:
        antwort, seite = abfrage("/anmelden", X_Forwarded_Proto="https")
        assert "PauschPilot ist auf HTTPS eingestellt" not in seite
        assert antwort.getheader("Strict-Transport-Security") == "max-age=31536000"
        # Kam die Anfrage beim Proxy unverschlüsselt an, erklärt PauschPilot das weiterhin
        antwort, seite = abfrage("/anmelden", X_Forwarded_Proto="http")
        assert "PauschPilot ist auf HTTPS eingestellt" in seite
        assert antwort.getheader("Strict-Transport-Security") is None


def test_mit_rk_proxy_gilt_die_adresse_des_rechners(tmp_path, monkeypatch):
    """Die Sperre nach Fehlversuchen braucht die Adresse des Rechners, nicht die des Proxys. Bei RK_PROXY=1 zählt nur
    der letzte Eintrag (den hat der eigene Proxy angehängt) – davor kann der Browser beliebiges vortäuschen."""
    app, gesehen = proxy_app(tmp_path, monkeypatch, proxy="1")
    with waitress(app) as abfrage:
        abfrage("/health", X_Forwarded_For="203.0.113.5", X_Forwarded_Proto="https")
        abfrage("/health", X_Forwarded_For="198.51.100.7, 203.0.113.6")
    assert [(adresse, art) for adresse, art, _ in gesehen] == [("203.0.113.5", "https"), ("203.0.113.6", "http")]


def test_ohne_rk_proxy_loescht_waitress_die_angaben_weiter(tmp_path, monkeypatch):
    """Ohne RK_PROXY bleibt alles wie bisher: Vorgetäuschte Proxy-Angaben kommen gar nicht erst an."""
    app, gesehen = proxy_app(tmp_path, monkeypatch, https="ja")
    with waitress(app) as abfrage:
        antwort, _ = abfrage("/anmelden", X_Forwarded_For="203.0.113.5", X_Forwarded_Proto="https")
    assert gesehen == [("127.0.0.1", "http", None)]
    assert antwort.getheader("Strict-Transport-Security") is None


def test_server_optionen(tmp_path, monkeypatch):
    app, _ = proxy_app(tmp_path, monkeypatch)
    assert server_optionen(app)["clear_untrusted_proxy_headers"] is True
    app, _ = proxy_app(tmp_path / "zwei", monkeypatch, proxy="2")
    assert server_optionen(app)["clear_untrusted_proxy_headers"] is False
    assert server_optionen(app)["threads"] == 4
