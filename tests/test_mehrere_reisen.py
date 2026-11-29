"""Mehrere Reisen derselben Person am selben Tag (Review B1, B2) und die Zeitumstellung.

- Je Kalendertag gibt es nur eine Pauschale. Die Mahlzeiten aller Reisen des Tages kürzen diese eine Pauschale,
  vom 24-Stunden-Satz des maßgebenden Landes – egal, bei welcher Reise die Mahlzeit angehakt ist.
- Eintägige Reisen: Zeitspannen werden vereinigt (Überschneidungen zählen nur einmal), ohne Rundung verglichen.
- Reisen, die sich überschneiden, bekommen eine Warnung. Festgeschriebene Reisen ändern sich nie.
- An den Tagen der Zeitumstellung zählt die echte Zeit.
"""
from datetime import datetime

import pytest

from rk.berechnung import berechne_reise, echte_sekunden, verrechne_ueberschneidungen
from test_app import admin_einrichten, als, db, einreichen_und_freigeben, mitarbeiter_anlegen, reise
from test_berechnung import P

dt = datetime.fromisoformat
DAENEMARK = P.get(2026, "Dänemark")


def verrechnen(*angaben, fest=(), unternehmer=False):
    """Reisen R-1, R-2, … berechnen und miteinander verrechnen. angaben: (Beginn, Ende, Zusatzangaben)."""
    reisen = []
    for i, (beginn, ende, mehr) in enumerate(angaben, 1):
        mehr = dict(mehr)
        land = mehr.pop("land", "Deutschland")
        erg = berechne_reise(dt(beginn), dt(ende), land, P, mahlzeiten_kuerzen=not unternehmer, **mehr)
        reisen.append({"id": i, "nr": f"R-{i}", "fest": i in fest, "beginn": beginn, "ergebnis": erg})
    verrechne_ueberschneidungen(reisen)
    return reisen


def am(reisen, datum):
    """Summe aller Reisen an einem Kalendertag in Cent."""
    return sum(t["betrag"] for r in reisen for t in r["ergebnis"]["tage"] if t["datum"] == datum)


def tag(reise, datum):
    return next(t for t in reise["ergebnis"]["tage"] if t["datum"] == datum)


def hinweise(reise):
    return " ".join(reise["ergebnis"]["warnungen"] + [h for t in reise["ergebnis"]["tage"] for h in t["hinweise"]])


# ---------------------------------------------------------------- B1: Mahlzeiten über zwei Reisen

@pytest.mark.parametrize("bei", ["R-1", "R-2"])
def test_wechseltag_mahlzeit_kuerzt_die_eine_pauschale(bei):
    """Review B1: Abendessen am Wechseltag – egal, bei welcher Reise angehakt: 14,00 − 11,20 = 2,80 €."""
    essen = {"tage": {"2026-03-04": {"a": True}}}
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-04T12:00", essen if bei == "R-1" else {}),
                      ("2026-03-04T15:00", "2026-03-05T18:00", essen if bei == "R-2" else {}))
    assert am([a, b], "2026-03-04") == 280
    assert tag(a, "2026-03-04")["betrag"] == 280 and tag(b, "2026-03-04")["betrag"] == 0
    assert a["ergebnis"]["summen"]["vma"] == 1400 + 2800 + 280
    assert b["ergebnis"]["summen"]["vma"] == 1400
    if bei == "R-2":
        assert "kürzt die Pauschale bei R-1" in hinweise(b) and tag(b, "2026-03-04")["kuerzung_bei"] == "R-1"
        assert tag(a, "2026-03-04")["verrechnet"] == {"art": "mahlzeiten", "mit": [{"id": 2, "nr": "R-2"}]}


@pytest.mark.parametrize("bei", ["R-1", "R-2"])
def test_zwei_kurze_reisen_mittagessen_kuerzt_mit(bei):
    """Review B1: 07–12 Uhr mit Mittagessen und 13–18 Uhr ergeben zusammen 14,00 − 11,20 = 2,80 €."""
    essen = {"tage": {"2026-03-02": {"m": True}}}
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-02T12:00", essen if bei == "R-1" else {}),
                      ("2026-03-02T13:00", "2026-03-02T18:00", essen if bei == "R-2" else {}))
    assert am([a, b], "2026-03-02") == 280
    assert tag(b, "2026-03-02")["verrechnet"]["art"] == "zusammen"


def test_bmf_beispiel_strassburg_kopenhagen():
    """BMF-Schreiben vom 05.12.2025: Frühstück in Straßburg, abends in Kopenhagen. Maßgebend ist Dänemark,
    gekürzt wird vom dänischen 24-Stunden-Satz: 50 € − 20 % von 75 € = 35,00 €."""
    a, b = verrechnen(("2026-03-02T20:00", "2026-03-03T09:00",
                       {"land": "Frankreich – im Übrigen", "tage": {"2026-03-03": {"f": True}}}),
                      ("2026-03-03T11:00", "2026-03-04T18:00", {"land": "Dänemark"}))
    assert am([a, b], "2026-03-03") == DAENEMARK.teil - DAENEMARK.voll * 20 // 100 == 3500
    assert tag(b, "2026-03-03")["kuerzung"] == 1500
    assert tag(a, "2026-03-03")["verrechnet"]["art"] == "wechsel"


def test_unternehmer_mahlzeiten_kuerzen_auch_ueber_zwei_reisen_nicht():
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-02T12:00", {"tage": {"2026-03-02": {"m": True}}}),
                      ("2026-03-02T13:00", "2026-03-02T18:00", {}), unternehmer=True)
    assert am([a, b], "2026-03-02") == 1400


def test_festgeschriebene_reise_bleibt_und_warnt():
    """Ist die Reise mit der Pauschale schon festgeschrieben, ändert sie sich nicht. Die neue Reise nennt den
    Betrag, der dort zu viel angesetzt ist, und wie man das korrigiert."""
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-04T12:00", {}),
                      ("2026-03-04T15:00", "2026-03-05T18:00", {"tage": {"2026-03-04": {"a": True}}}), fest=(1,))
    assert tag(a, "2026-03-04")["betrag"] == 1400 and "verrechnet" not in tag(a, "2026-03-04")
    assert tag(b, "2026-03-04")["betrag"] == 0
    assert ("Am 04.03. ist bei R-1 (festgeschrieben) 11,20 € zu viel angesetzt" in hinweise(b)
            and "R-1 stornieren und als Kopie neu erfassen" in hinweise(b))
    assert not a["ergebnis"]["warnungen"]


def test_festgeschriebene_reise_mit_mahlzeit_und_hoeherem_satz_danach():
    """Festgeschrieben: Abreisetag Frankreich mit Frühstück (36 − 10,60). Die neue Reise nach Dänemark trägt den
    Rest, damit der Tag insgesamt wieder 35,00 € ergibt."""
    a, b = verrechnen(("2026-03-02T20:00", "2026-03-03T09:00",
                       {"land": "Frankreich – im Übrigen", "tage": {"2026-03-03": {"f": True}}}),
                      ("2026-03-03T11:00", "2026-03-04T18:00", {"land": "Dänemark"}), fest=(1,))
    assert tag(a, "2026-03-03")["betrag"] == 2540
    assert tag(b, "2026-03-03")["verrechnet"]["art"] == "differenz"
    assert am([a, b], "2026-03-03") == 3500


def test_ohne_zweite_reise_wie_bisher():
    a, = verrechnen(("2026-03-02T07:00", "2026-03-04T12:00", {"tage": {"2026-03-04": {"a": True}}}))
    assert a["ergebnis"]["summen"]["vma"] == 1400 + 2800 + 280
    assert not a["ergebnis"]["warnungen"]


# ---------------------------------------------------------------- B2: Zeitspannen statt Stundensumme

@pytest.mark.parametrize("zeiten, ueberschneidung", [
    ([("08:00", "12:30"), ("08:00", "12:30")], True),               # doppelt erfasst: 4,5 Std.
    ([("08:00", "13:00"), ("10:00", "15:00")], True),               # real 7 Std.
    ([("06:00", "08:40"), ("09:00", "11:40"), ("12:00", "14:40")], False),  # genau 8:00 Std.
])
def test_hoechstens_acht_stunden_ergeben_keine_pauschale(zeiten, ueberschneidung):
    reisen = verrechnen(*[(f"2026-03-02T{v}", f"2026-03-02T{b}", {}) for v, b in zeiten])
    assert am(reisen, "2026-03-02") == 0
    assert any("Überschneidet sich zeitlich" in hinweise(r) for r in reisen) == ueberschneidung


def test_mehr_als_acht_stunden_mit_luecke():
    a, b = verrechnen(("2026-03-02T06:00", "2026-03-02T10:00", {}), ("2026-03-02T10:30", "2026-03-02T15:00", {}))
    assert am([a, b], "2026-03-02") == 1400
    assert tag(b, "2026-03-02")["verrechnet"] == {"art": "zusammen", "mit": [{"id": 1, "nr": "R-1"}], "stunden": 8.5}


def test_ueberschneidung_nennt_die_andere_reise():
    a, b = verrechnen(("2026-03-02T08:00", "2026-03-02T13:00", {}), ("2026-03-02T10:00", "2026-03-02T15:00", {}))
    assert "Überschneidet sich zeitlich mit R-2 (02.03. 10:00–15:00)" in hinweise(a)
    assert "Überschneidet sich zeitlich mit R-1 (02.03. 08:00–13:00)" in hinweise(b)


def test_aneinander_anschliessende_reisen_ueberschneiden_sich_nicht():
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-04T12:00", {}), ("2026-03-04T12:00", "2026-03-05T18:00", {}))
    assert not any("Überschneidet" in hinweise(r) for r in (a, b))


def test_festgeschriebene_reise_bekommt_keine_ueberschneidungswarnung():
    a, b = verrechnen(("2026-03-02T08:00", "2026-03-02T13:00", {}), ("2026-03-02T10:00", "2026-03-02T15:00", {}),
                      fest=(1,))
    assert "Überschneidet" not in hinweise(a) and "Überschneidet sich zeitlich mit R-1" in hinweise(b)


def test_ueberschneidung_in_der_app_sichtbar(app):
    admin = admin_einrichten(app)
    reise(admin, ziel="Hamburg")
    reise(admin, ziel="Kiel")  # gleiche Zeit: 06:00–20:00
    assert db(app).execute("SELECT COUNT(*) FROM reisen").fetchone()[0] == 2
    s = admin.get("/").get_data(as_text=True)   # Übersicht: Hinweis an beiden Reisen
    assert "Überschneidet sich zeitlich mit R-2026-001" in s and "Überschneidet sich zeitlich mit R-2026-002" in s
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10", "ende_zeit": "20:00",
             "land": "Deutschland", "tage_json": "{}"}
    j = admin.post("/api/berechnen", data=daten).get_json()   # Vorschau einer dritten Reise zur selben Zeit
    assert j["summen"]["vma"] == "0,00 €"
    assert any("Überschneidet sich zeitlich mit R-2026-001" in w for w in j["warnungen"])


def test_spalte_kuerzung_nennt_die_reise_mit_der_pauschale(app):
    """Die Reise, bei der das Abendessen angehakt ist, zeigt in der Spalte „Kürzung“, wo es abgezogen wird –
    in der Vorschau, auf der Seite und in der PDF-Abrechnung."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    eid = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    reise(erika, tag="2026-03-02", ende_tag="2026-03-04", beginn_zeit="07:00", ende_zeit="12:00")
    abend = '{"2026-03-04": {"a": true}}'
    reise(erika, tag="2026-03-04", ende_tag="2026-03-05", beginn_zeit="15:00", ende_zeit="18:00", tage_json=abend)
    a_id, b_id = [x[0] for x in db(app).execute("SELECT id FROM reisen ORDER BY id")]
    daten = {"beginn_datum": "2026-03-04", "beginn_zeit": "15:00", "ende_datum": "2026-03-05", "ende_zeit": "18:00",
             "land": "Deutschland", "tage_json": abend, "id": str(b_id)}
    j = erika.post("/api/berechnen", data=daten).get_json()
    assert j["tage"][0]["kuerzung"] == "bei R-2026-001" and j["tage"][0]["betrag"] == "0,00 €"
    daten.update(beginn_datum="2026-03-02", beginn_zeit="07:00", ende_datum="2026-03-04", ende_zeit="12:00",
                 tage_json="{}", id=str(a_id))
    j = erika.post("/api/berechnen", data=daten).get_json()
    assert j["tage"][-1]["kuerzung"] == "-11,20 €" and j["tage"][-1]["betrag"] == "2,80 €"
    einreichen_und_freigeben(erika, admin, eid)
    assert "bei R-2026-001" in erika.get(f"/reise/{b_id}").get_data(as_text=True)
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid)})
    assert db(app).execute("SELECT summe FROM abrechnungen").fetchone()[0] == 1400 + 2800 + 280 + 1400


# ---------------------------------------------------------------- Zeitumstellung

def test_echte_zeit_bei_der_zeitumstellung():
    assert echte_sekunden(dt("2026-03-29T00:00"), dt("2026-03-29T08:30")) == 7.5 * 3600
    assert echte_sekunden(dt("2026-10-25T00:00"), dt("2026-10-25T07:30")) == 8.5 * 3600
    assert echte_sekunden(dt("2026-03-02T00:00"), dt("2026-03-02T08:30")) == 8.5 * 3600
    assert echte_sekunden(dt("2026-03-29T01:59"), dt("2026-03-29T03:00")) == 60   # 2 bis 3 Uhr gibt es nicht


@pytest.mark.parametrize("beginn, ende, stunden, betrag", [
    ("2026-03-29T00:00", "2026-03-29T08:30", 7.5, 0),       # Uhr springt vor: nur 7,5 Std.
    ("2026-10-25T00:00", "2026-10-25T07:30", 8.5, 1400),    # Uhr springt zurück: 8,5 Std.
    ("2026-03-02T00:00", "2026-03-02T08:30", 8.5, 1400),    # normaler Tag
])
def test_eintaegige_reise_an_der_zeitumstellung(beginn, ende, stunden, betrag):
    e = berechne_reise(dt(beginn), dt(ende), "Deutschland", P)
    assert e["tage"][0]["stunden"] == stunden and e["summen"]["vma"] == betrag


def test_voller_tag_bleibt_voll_auch_mit_23_stunden():
    e = berechne_reise(dt("2026-03-28T20:00"), dt("2026-03-30T06:00"), "Deutschland", P, ohne_uebernachtung=True)
    assert [(t["art"], t["stunden"]) for t in e["tage"]] == [("teiltag", 4.0), ("voll", 23.0), ("teiltag", 6.0)]
    assert e["summen"]["vma"] == 2800
    e = berechne_reise(dt("2026-03-28T08:00"), dt("2026-03-30T18:00"), "Deutschland", P)
    assert e["summen"]["vma"] == 1400 + 2800 + 1400
