"""Zuzahlung zu Mahlzeiten (Review E, § 9 Abs. 4a Satz 10 EStG).

Was der Arbeitnehmer für eine gestellte Mahlzeit selbst zahlt, mindert die Kürzung genau dieser Mahlzeit, höchstens
bis 0 € (BMF-Schreiben vom 25.11.2020, Rz. 77). Ein Rest mindert keine andere Mahlzeit. Bei Unternehmern kürzt ohnehin
keine Mahlzeit. Gespeichert wird die Zuzahlung in `tage_json` je Tag (zf, zm, za) – keine Änderung der Datenbank.
"""
import json

import pytest

from rk.berechnung import berechne_reise, zuzahlung_cent
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen, reise
from test_berechnung import P
from test_mehrere_reisen import am, dt, hinweise, tag, verrechnen

TAG = "2026-03-10"


def eintaegig(tage, **mehr):
    erg = berechne_reise(dt(f"{TAG}T06:00"), dt(f"{TAG}T20:00"), "Deutschland", P, tage={TAG: tage}, **mehr)
    return erg["tage"][0]


@pytest.mark.parametrize("text, cent", [("2,50", 250), ("2.5", 250), ("1.000,00", 100_000), (3, 300), ("", 0),
                                        (None, 0), ("abc", 0), ("-1", 0), ("inf", 0), ("5000", 100_000)])
def test_zuzahlung_lesen(text, cent):
    assert zuzahlung_cent(text) == cent


def test_zuzahlung_mindert_die_kuerzung_dieser_mahlzeit():
    t = eintaegig({"m": True, "zm": "3,00"})
    assert (t["brutto"], t["kuerzung"], t["betrag"]) == (1400, 820, 580)   # 11,20 − 3,00 = 8,20 €
    assert t["zuzahlung"] == {"m": 300}
    assert any("Zuzahlung zum Mittagessen am 10.03.: 3,00 €" in h for h in t["hinweise"])


def test_hoehere_zuzahlung_mindert_keine_andere_mahlzeit():
    t = eintaegig({"m": True, "a": True, "zm": "20,00"})
    assert t["kuerzung"] == 1120 and t["betrag"] == 280   # Mittag 0 €, Abend weiter 11,20 €


def test_zuzahlung_ohne_haken_und_bei_unternehmern_ohne_wirkung():
    assert eintaegig({"zm": "3,00"})["betrag"] == 1400
    t = eintaegig({"m": True, "zm": "3,00"}, mahlzeiten_kuerzen=False)
    assert t["kuerzung"] == 0 and t["zuzahlung"] == {}


def test_ueber_mitternacht_zaehlt_die_zuzahlung_beim_tag_mit_pauschale():
    """18–10 Uhr ohne Übernachtung: Pauschale am 11.03., das Abendessen vom 10.03. kürzt dort mit – mit Zuzahlung."""
    erg = berechne_reise(dt("2026-03-10T18:00"), dt("2026-03-11T10:00"), "Deutschland", P, ohne_uebernachtung=True,
                         tage={"2026-03-10": {"a": True, "za": "2,00"}})
    mit = next(t for t in erg["tage"] if t["brutto"])
    assert mit["datum"] == "2026-03-11" and mit["kuerzung"] == 920 and mit["betrag"] == 480


def test_zwei_reisen_am_selben_tag():
    """07–12 Uhr mit Mittagessen (3,00 € selbst bezahlt) und 13–18 Uhr: 14,00 − (11,20 − 3,00) = 5,80 €."""
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-02T12:00", {"tage": {"2026-03-02": {"m": True, "zm": "3"}}}),
                      ("2026-03-02T13:00", "2026-03-02T18:00", {}))
    assert am([a, b], "2026-03-02") == 580
    assert "Zuzahlung zum Mittagessen" in hinweise(a)
    assert tag(b, "2026-03-02")["verrechnet"]["art"] == "zusammen"


# ---------------------------------------------------------------- Formular

def test_formular_prueft_und_speichert_einheitlich(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    falsch = reise(erika, tage_json=json.dumps({TAG: {"m": True, "zm": "drei Euro"}}), follow_redirects=True)
    assert "Die Zuzahlung zum Mittagessen am 10.03.2026 ist keine gültige Zahl." in falsch.get_data(as_text=True)
    zu_hoch = reise(erika, tage_json=json.dumps({TAG: {"m": True, "zm": "1500"}}), follow_redirects=True)
    assert "muss zwischen 0 und 1.000 € liegen" in zu_hoch.get_data(as_text=True)
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM reisen").fetchone()[0] == 0
    reise(erika, tage_json=json.dumps({TAG: {"m": True, "zm": "3.5", "zf": " "}}), festschreiben="1")
    z = con.execute("SELECT * FROM reisen").fetchone()
    assert json.loads(z["tage_json"])[TAG] == {"m": True, "zm": "3,50"}
    erg = json.loads(z["ergebnis_json"])
    assert erg["tage"][0]["kuerzung"] == 1120 - 350 and erg["summen"]["vma"] == 1400 - 770
    seite = erika.get(f"/reise/{z['id']}").get_data(as_text=True)
    assert "Zuz. 3,50 €" in seite   # auch in der festgeschriebenen Ansicht


def test_live_berechnung_liefert_die_zuzahlung(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    daten = {"beginn_datum": TAG, "beginn_zeit": "06:00", "ende_datum": TAG, "ende_zeit": "20:00", "ziel": "Hamburg",
             "land": "Deutschland", "anlass": "Termin", "tage_json": json.dumps({TAG: {"f": True, "zf": "1,00"}})}
    j = erika.post("/api/berechnen", data=daten).get_json()
    assert j["ok"] and j["tage"][0]["zuzahlung"] == {"f": "1,00 €"} and j["tage"][0]["kuerzung"] == "-4,60 €"


def test_zuzahlung_steht_auf_der_abrechnung(app):
    import io

    from pypdf import PdfReader
    from test_app import einreichen_und_freigeben
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tage_json=json.dumps({TAG: {"a": True, "za": "4,00"}}))
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    einreichen_und_freigeben(erika, admin, eid)
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid)})
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    text = " ".join(s.extract_text() for s in PdfReader(io.BytesIO(admin.get(f"/abrechnung/{aid}/pdf").data)).pages)
    text = " ".join(text.split())
    assert "Zuzahlung zum Abendessen am 10.03.: 4,00 €" in text and "7,20" in text   # 11,20 − 4,00
