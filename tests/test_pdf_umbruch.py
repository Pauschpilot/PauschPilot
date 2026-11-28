"""PDF-Abrechnung: Eine Zwischenüberschrift steht nie allein unten auf einer Seite – auch nicht, wenn der rote
Hinweis für den Steuerberater (Unternehmer mit Mahlzeiten) zusätzlichen Platz braucht."""
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from conftest import START
from rk import create_app
from test_app import admin_einrichten, db, reise

UEBERSCHRIFTEN = {"Übersicht der Reisen": "Nr.", "Buchungsvorschlag (DATEV)": "Belegdatum",
                  "Einzelnachweis je Reise": "Datum"}


@pytest.mark.parametrize("weitere", range(7))
def test_ueberschrift_nie_allein_am_seitenende(tmp_path, monkeypatch, weitere):
    monkeypatch.setenv("RK_PASSWORT", START)
    app = create_app(str(tmp_path / "daten"))
    app.config["TESTING"] = True
    admin = admin_einrichten(app)  # Unternehmer: Mahlzeiten kürzen nicht, dafür der rote Kasten im PDF
    reise(admin, tag="2026-10-06", ende_tag="2026-10-09", ziel="Paris",
          land="Frankreich – Paris sowie Departements 77, 78, 91 bis 95",
          tage_json=json.dumps({"2026-10-07": {"f": True}, "2026-10-08": {"f": True, "a": True},
                                "2026-10-09": {"f": True}}))
    for i in range(weitere):  # schiebt die Überschriften Stück für Stück nach unten
        reise(admin, tag=f"2026-10-{12 + i}", ziel=f"Chemnitz {i}")
    admin.post("/abrechnung/erstellen", data={"von": "2026-10-01", "bis": "2026-10-31"})
    name = db(app).execute("SELECT pdf FROM abrechnungen").fetchone()[0]
    seiten = [s.extract_text() or "" for s in PdfReader(Path(app.config["DATEN"]) / "abrechnungen" / name).pages]
    assert "Aus den Hotelrechnungen herauszurechnen" in seiten[0]
    for nr, text in enumerate(seiten, 1):
        for ueberschrift, danach in UEBERSCHRIFTEN.items():
            if ueberschrift in text:
                assert danach in text.split(ueberschrift, 1)[1], \
                    f"Seite {nr}: „{ueberschrift}“ steht allein am Seitenende"
