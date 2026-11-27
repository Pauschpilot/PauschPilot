"""Gemeinsame Test-Vorlagen."""
import secrets

import flask
import pytest
from flask.testing import FlaskClient

from rk import create_app

START = "Start-Passwort-1"


class PruefzeichenClient(FlaskClient):
    """Test-Client, der bei POST das Prüfzeichen der Sitzung mitschickt – so wie das versteckte Feld im Formular.
    Mit `ohne_pruefzeichen=True` lässt sich prüfen, was ohne Prüfzeichen passiert."""

    def open(self, *args, **kwargs):
        ohne = kwargs.pop("ohne_pruefzeichen", False)
        methode = (kwargs.get("method") or "GET").upper()
        if not ohne and methode not in ("GET", "HEAD", "OPTIONS"):
            daten = kwargs.get("data")
            if daten is None or isinstance(daten, dict):
                daten = dict(daten or {})
                if "csrf" not in daten:
                    with self.session_transaction() as sitzung:
                        wert = sitzung.get("csrf") or secrets.token_urlsafe(32)
                        sitzung["csrf"] = wert
                    daten["csrf"] = wert
                kwargs["data"] = daten
        return super().open(*args, **kwargs)


flask.Flask.test_client_class = PruefzeichenClient


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """Frische PauschPilot-Instanz mit leerem Datenordner; Startpasswort für admin: START."""
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.delenv("RK_PASSWORT_ZURUECKSETZEN", raising=False)
    monkeypatch.delenv("RK_INSTANZ", raising=False)
    anwendung = create_app(str(tmp_path / "daten"))
    anwendung.config["TESTING"] = True
    return anwendung
