"""Eingaben prüfen (Review B3, C3, PDF-Textlängen, Plausibilität).

- Eine leere Uhrzeit wird abgelehnt statt still 0:00 Uhr.
- Datum und Uhrzeit nur in der Form der Eingabefelder (JJJJ-MM-TT, HH:MM); ungültige Zeiträume führen mit Meldung
  zurück statt zu einem Serverfehler.
- Ziel, Anlass, Kunde und Notiz sind begrenzt; auch ältere, sehr lange Texte verhindern keine Abrechnung mehr.
- Hinweise auf typische Eingabefehler: Rückreisetag „Deutschland“, kurze Reise mit Übernachtung,
  Hotelfrühstück zusammen mit Übernachtungspauschale.
- Durchsicht 1.20.0 (Befunde 3, 5, 6, 7): „1.200“ ist 1200 (auch beim erneuten Speichern einer Reise mit 1.200 km),
  eine ungültige Sachkontenlänge stört die Abrechnungsseite nicht, Namen sind nicht leer und höchstens 80 Zeichen lang,
  und von den Angaben je Tag bleibt nur, was die Tagestabelle selbst sendet.
"""
import json
import re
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


# ---------------------------------------------------------------- Durchsicht 1.20.0: Befunde 3, 5, 6, 7
@pytest.mark.parametrize("text, wert", [("1.200", 1200), ("1.200,5", 1200.5), ("12.345.678", 12345678), ("1200", 1200),
                                         ("2.50", 2.5), ("1.5", 1.5), ("0.300", 0.3), ("0,30", 0.3), ("1.2000", 1.2),
                                         ("28", 28), ("", 0)])
def test_zahl_mit_tausenderpunkt(text, wert):
    from rk.db import zahl
    assert zahl(text) == wert


def test_zuzahlung_und_eingabefeld_passen_dazu():
    from rk.berechnung import zuzahlung_cent
    from rk.formate import zahl_de, zahl_eingabe
    assert zuzahlung_cent("1.000") == 100_000 and zuzahlung_cent("2.50") == 250 and zuzahlung_cent("2,50") == 250
    assert zahl_eingabe(1200.0) == "1200" and zahl_eingabe(1234.25) == "1234,25" and zahl_eingabe(0.3) == "0,3"
    assert zahl_de(1200.0) == "1.200"  # Anzeige wie bisher mit Tausenderpunkt


def test_reise_mit_1200_km_bleibt_beim_erneuten_speichern(app):
    """Das Feld zeigte „1.200“ und las es beim Speichern als 1,2 km."""
    admin = admin_einrichten(app)
    reise(admin, km="1.200")
    con = db(app)
    rid, km = con.execute("SELECT id, km FROM reisen").fetchone()
    assert km == 1200
    seite = admin.get(f"/reise/{rid}").get_data(as_text=True)
    feld = re.search(r'name="km" value="([^"]*)"', seite).group(1)
    assert feld == "1200"
    admin.post(f"/reise/{rid}", data={"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10",
                                      "ende_zeit": "20:00", "ziel": "Hamburg", "land": "Deutschland",
                                      "anlass": "Kundentermin", "tage_json": "{}", "km": feld})
    assert con.execute("SELECT km FROM reisen").fetchone()[0] == 1200


def einstellung(app, schluessel):
    return db(app).execute("SELECT wert FROM einstellungen WHERE schluessel = ?", (schluessel,)).fetchone()[0]


def test_sachkontenlaenge_wird_geprueft_und_stoert_die_abrechnung_nicht(app):
    admin = admin_einrichten(app)
    reise(admin)
    for wert in ("4,5", "1e1", "12", "vier"):
        r = admin.post("/einstellungen", data={"sachkontenlaenge": wert, "km_satz": "0,30"}, follow_redirects=True)
        assert "Sachkontenlänge muss eine ganze Zahl von 4 bis 8" in r.get_data(as_text=True)
        assert einstellung(app, "sachkontenlaenge") == "4"
    admin.post("/einstellungen", data={"sachkontenlaenge": "6", "km_satz": "0,30", "buchung_je": "quatsch",
                                       "wj_beginn_monat": "13", "diktatkuerzel": "ABCDE", "firma": "F" * 500})
    assert einstellung(app, "sachkontenlaenge") == "6" and einstellung(app, "buchung_je") == "reise"
    assert einstellung(app, "wj_beginn_monat") == "1" and einstellung(app, "diktatkuerzel") == "AB"
    assert len(einstellung(app, "firma")) == 200
    # Ein alter, ungültiger Wert in der Datenbank (vor dieser Prüfung gespeichert) gilt als 4
    con = db(app)
    con.execute("UPDATE einstellungen SET wert = '4,5' WHERE schluessel = 'sachkontenlaenge'")
    con.commit()
    assert admin.get("/abrechnung?monat=2026-03").status_code == 200
    assert admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"}).status_code == 302
    assert con.execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 1


def test_name_nicht_leer_und_hoechstens_80_zeichen(app):
    admin = admin_einrichten(app)
    r = admin.post("/profil", data={"name": "  ", "steuersatz": "42"}, follow_redirects=True)
    assert "Bitte trag deinen Namen ein" in r.get_data(as_text=True)
    con = db(app)
    assert con.execute("SELECT name FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] == "Max Admin"
    admin.post("/profil", data={"name": "A" * 500, "steuersatz": "42"})
    assert len(con.execute("SELECT name FROM nutzer WHERE benutzername = 'admin'").fetchone()[0]) == 80
    admin.post("/benutzer", data={"benutzername": "erika", "name": "E" * 500, "rolle": "nutzer",
                                  "passwort": "erstes-pw-123", "passwort2": "erstes-pw-123"})
    eid, name = con.execute("SELECT id, name FROM nutzer WHERE benutzername = 'erika'").fetchone()
    assert len(name) == 80
    admin.post(f"/benutzer/{eid}", data={"name": "X" * 500, "rolle": "nutzer", "aktiv": "1"})
    assert len(con.execute("SELECT name FROM nutzer WHERE id = ?", (eid,)).fetchone()[0]) == 80


def test_tagesangaben_nur_was_die_tagestabelle_sendet(app):
    admin = admin_einrichten(app)
    tage = {
        "2026-03-10": {"f": 1, "m": False, "land": ["kein", "Text"], "zf": "2,50", "fremd": "x" * 5000, "u": {"a": 1}},
        "2026-03-11": {"land": "  Österreich\n ", "a": "ja", "zm": ["Liste"], "za": 3},
        "2026-04-01": {"f": True},        # liegt nicht in der Reise
        "kein-datum": {"f": True},
        "2026-03-12": "kein Verzeichnis",
        "2026-03-12 ": {"fremd": 1},
    }
    r = reise(admin, tag="2026-03-10", ende_tag="2026-03-11", laender_tageweise="1", tage_json=json.dumps(tage))
    assert r.status_code == 302
    gespeichert = json.loads(db(app).execute("SELECT tage_json FROM reisen").fetchone()[0])
    assert gespeichert == {"2026-03-10": {"f": True, "m": False, "u": True, "zf": "2,50"},
                           "2026-03-11": {"a": True, "land": "Österreich", "za": "3,00"}}
    assert admin.get("/?wer=alle").status_code == 200


def test_sehr_grosse_tagesangaben_bleiben_klein(app):
    admin = admin_einrichten(app)
    tage = {"2026-03-10": {"land": "L" * 100_000, "fremd": "9" * 100_000, "f": True, "zf": "2,50" + " " * 100_000}}
    assert reise(admin, laender_tageweise="1", tage_json=json.dumps(tage)).status_code == 302
    assert len(db(app).execute("SELECT tage_json FROM reisen").fetchone()[0]) < 400
