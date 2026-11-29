"""Eingaben prüfen (Review B3, C3, PDF-Textlängen, Plausibilität).

- Eine leere Uhrzeit wird abgelehnt statt still 0:00 Uhr.
- Datum und Uhrzeit nur in der Form der Eingabefelder (JJJJ-MM-TT, HH:MM); ungültige Zeiträume führen mit Meldung
  zurück statt zu einem Serverfehler.
- Ziel, Anlass, Kunde und Notiz sind begrenzt; auch ältere, sehr lange Texte verhindern keine Abrechnung mehr.
- Hinweise auf typische Eingabefehler: Rückreisetag „Deutschland“, kurze Reise mit Übernachtung,
  Hotelfrühstück zusammen mit Übernachtungspauschale.
"""
from datetime import datetime

import pytest

from rk.berechnung import berechne_reise
from rk.db import datum_streng, monat_streng, uhrzeit_streng
from test_app import admin_einrichten, db, reise
from test_berechnung import P
from test_bewirtung import anlegen, zeile

dt = datetime.fromisoformat


def anzahl_reisen(app):
    return db(app).execute("SELECT COUNT(*) FROM reisen").fetchone()[0]


def warnungen(e):
    return " ".join(e["warnungen"])


# ---------------------------------------------------------------- B3: leere Uhrzeit

@pytest.mark.parametrize("feld", ["beginn_zeit", "ende_zeit"])
def test_leere_uhrzeit_wird_abgelehnt(app, feld):
    admin = admin_einrichten(app)
    s = reise(admin, **{feld: ""}).get_data(as_text=True)
    assert "Bitte die Uhrzeit für Beginn und Ende angeben." in s
    assert anzahl_reisen(app) == 0
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "08:00", "ende_datum": "2026-03-10", "ende_zeit": "17:00",
             "land": "Deutschland", "tage_json": "{}", feld: ""}
    j = admin.post("/api/berechnen", data=daten).get_json()
    assert j["ok"] is False and "Bitte die Uhrzeit für Beginn und Ende angeben." in j["fehler"]


# ---------------------------------------------------------------- C3: Datum und Uhrzeit strikt

@pytest.mark.parametrize("feld, wert", [
    ("beginn_datum", "2026-W11-2"), ("beginn_datum", "20260310"), ("beginn_datum", "2026-3-10"),
    ("beginn_datum", "2026-03-10T06:00"), ("beginn_datum", "1999-12-31"),
    ("beginn_zeit", "06:00:00"), ("beginn_zeit", "06:00+01:00"), ("beginn_zeit", "6:00"), ("beginn_zeit", "25:00"),
])
def test_datum_und_uhrzeit_nur_in_der_form_der_eingabefelder(app, feld, wert):
    admin = admin_einrichten(app)
    s = reise(admin, **{feld: wert}).get_data(as_text=True)
    assert "Bitte Beginn und Ende mit Datum und Uhrzeit angeben." in s
    assert anzahl_reisen(app) == 0
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10", "ende_zeit": "20:00",
             "land": "Deutschland", "tage_json": "{}", feld: wert}
    antwort = admin.post("/api/berechnen", data=daten)
    assert antwort.status_code == 200 and antwort.get_json()["ok"] is False


def test_gueltige_reise_wird_einheitlich_gespeichert(app):
    admin = admin_einrichten(app)
    reise(admin, beginn_zeit=" 06:00 ")
    assert tuple(db(app).execute("SELECT beginn, ende FROM reisen").fetchone()) == ("2026-03-10T06:00", "2026-03-10T20:00")
    assert admin.get("/?wer=alle").status_code == 200


def test_hilfsfunktionen():
    assert datum_streng("2026-03-10").isoformat() == "2026-03-10"
    assert uhrzeit_streng("07:05").isoformat() == "07:05:00"
    assert monat_streng("2026-12") == (2026, 12)
    for falsch in ("2026-13", "2026-00", "abc", "2026-1", "1999-12"):
        with pytest.raises(ValueError):
            monat_streng(falsch)


@pytest.mark.parametrize("methode, pfad, daten", [
    ("get", "/abrechnung/vorschau.pdf?monat=2026-13", None),
    ("get", "/abrechnung/vorschau.pdf?monat=abc", None),
    ("get", "/abrechnung/vorschau.pdf?von=x&bis=y", None),
    ("post", "/abrechnung/erstellen", {"von": "x", "bis": "y"}),
    ("post", "/abrechnung/festschreiben", {"von": "2026-W11-2", "bis": "2026-03-31"}),
    ("post", "/abrechnung/erstellen", {"von": "2026-03-31", "bis": "2026-03-01"}),
    ("get", "/abrechnung?von=2026-03-31&bis=2026-03-01", None),
    ("get", "/abrechnung?monat=2026-13", None),
])
def test_ungueltiger_zeitraum_fuehrt_zurueck(app, methode, pfad, daten):
    admin = admin_einrichten(app)
    reise(admin)
    antwort = getattr(admin, methode)(pfad, data=daten) if daten else getattr(admin, methode)(pfad)
    assert antwort.status_code == 302 and antwort.headers["Location"].endswith("/abrechnung")
    assert "Der Zeitraum ist ungültig." in admin.get("/abrechnung").get_data(as_text=True)
    assert db(app).execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 0


def test_bewirtung_nur_mit_gueltigem_tag(app):
    admin = admin_einrichten(app)
    s = anlegen(admin, tag="2026-W11-2").get_data(as_text=True)
    assert "Bitte den Tag der Bewirtung angeben." in s and zeile(app) is None


def test_datum_der_unterschrift_streng(app):
    admin = admin_einrichten(app)
    reise(admin)
    s = admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "datum": "2026-W14-1"},
                   follow_redirects=True).get_data(as_text=True)
    assert "Das Datum für die Unterschrift ist ungültig." in s


# ---------------------------------------------------------------- Textlängen und PDF

def test_lange_texte_werden_begrenzt_und_abgerechnet(app):
    admin = admin_einrichten(app)
    reise(admin, ziel="Z" * 500, anlass="A" * 2000, kunde="K" * 500, notiz="N" * 5000)
    assert tuple(db(app).execute("SELECT length(ziel), length(anlass), length(kunde), length(notiz) FROM reisen")
                 .fetchone()) == (120, 300, 120, 1000)
    s = admin.get("/reise/neu").get_data(as_text=True)
    for feld, laenge in (("ziel", 120), ("anlass", 300), ("kunde", 120)):
        assert f'list="liste-{feld}" maxlength="{laenge}"' in s
    assert '<textarea name="notiz" rows="2" maxlength="1000">' in s
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    assert db(app).execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 1


def test_aeltere_sehr_lange_texte_verhindern_die_abrechnung_nicht(app):
    """Review: Ab etwa 1.870 Zeichen brach das PDF ab (500), die ganze Monatsabrechnung war blockiert."""
    admin = admin_einrichten(app)
    reise(admin)
    con = db(app)
    con.execute("UPDATE reisen SET ziel = ?, anlass = ?, kunde = ?", ("Z" * 3000, "A " * 3000, "K" * 3000))
    con.commit()
    assert admin.get("/abrechnung/vorschau.pdf?monat=2026-03").status_code == 200
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    assert db(app).execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 1


# ---------------------------------------------------------------- Plausibilität

def test_rueckreisetag_deutschland_bei_auslandsreise():
    tage = {"2026-11-10": {"land": "Niederlande"}, "2026-11-11": {"land": "Niederlande"},
            "2026-11-12": {"land": "Deutschland"}}
    e = berechne_reise(dt("2026-11-10T07:00"), dt("2026-11-12T17:00"), "Niederlande", P, tage=tage,
                       laender_tageweise=True)
    assert "Rückreisetag aus dem Ausland (12.11.)" in warnungen(e)
    del tage["2026-11-12"]   # Rückreisetag mit dem Satz der Niederlande: kein Hinweis
    e = berechne_reise(dt("2026-11-10T07:00"), dt("2026-11-12T17:00"), "Niederlande", P, tage=tage,
                       laender_tageweise=True)
    assert "Rückreisetag" not in warnungen(e)
    e = berechne_reise(dt("2026-11-10T07:00"), dt("2026-11-12T17:00"), "Deutschland", P, laender_tageweise=True)
    assert "Rückreisetag" not in warnungen(e)


def test_kurze_reise_ueber_mitternacht_mit_uebernachtung():
    e = berechne_reise(dt("2026-03-02T22:00"), dt("2026-03-03T01:00"), "Deutschland", P)
    assert "Reise über Mitternacht mit nur 3,0 Std. und Übernachtung" in warnungen(e)
    e = berechne_reise(dt("2026-03-02T22:00"), dt("2026-03-03T01:00"), "Deutschland", P, ohne_uebernachtung=True)
    assert "Übernachtung: Hast du" not in warnungen(e) and e["summen"]["vma"] == 0
    e = berechne_reise(dt("2026-03-02T18:00"), dt("2026-03-03T09:00"), "Deutschland", P)
    assert "Hast du wirklich" not in warnungen(e)


def test_hotelfruehstueck_und_uebernachtungspauschale():
    def rechne(fruehstueck, nacht):
        return berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-04T18:00"), "Deutschland", P,
                              fruehstueck_inkl=fruehstueck, tage={"2026-03-02": {"u": nacht}},
                              uebernachtung_erlaubt=True)
    assert "passen nicht zusammen" in warnungen(rechne(True, True))
    assert "passen nicht zusammen" not in warnungen(rechne(True, False))
    assert "passen nicht zusammen" not in warnungen(rechne(False, True))
