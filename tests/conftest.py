"""Gemeinsame Test-Vorlagen."""
import pytest

from rk import create_app

START = "Start-Passwort-1"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """Frische PauschPilot-Instanz mit leerem Datenordner; Startpasswort für admin: START."""
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.delenv("RK_PASSWORT_ZURUECKSETZEN", raising=False)
    anwendung = create_app(str(tmp_path / "daten"))
    anwendung.config["TESTING"] = True
    return anwendung
