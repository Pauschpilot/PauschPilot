"""Mehrere Reisen derselben Person am selben Tag (Review B1, B2) und die Zeitumstellung.

- Je Kalendertag gibt es nur eine Pauschale. Die Mahlzeiten aller Reisen des Tages kürzen diese eine Pauschale,
  vom 24-Stunden-Satz des maßgebenden Landes – egal, bei welcher Reise die Mahlzeit angehakt ist.
- Eintägige Reisen: Zeitspannen werden vereinigt (Überschneidungen zählen nur einmal), ohne Rundung verglichen.
- Reisen, die sich überschneiden, bekommen eine Warnung. Festgeschriebene Reisen ändern ihre Beträge nie.
- Ist an einem Tag bei festgeschriebenen Reisen zu viel angesetzt, warnen alle Reisen des Tages – auch wenn alle
  festgeschrieben sind (Altbestand aus einer älteren Version). Der maßgebende Satz kommt aus dem eigenen Satz jeder
  Reise, nicht aus einem schon verrechneten Betrag (Review zu 1.20.0).
- An den Tagen der Zeitumstellung zählt die echte Zeit.
"""
import json
from datetime import datetime

import pytest

from rk.berechnung import berechne_reise, echte_sekunden, summiere, verrechne_ueberschneidungen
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


def berechnet(i, beginn, ende, mehr, fest=True):
    """Eine Reise R-i, berechnet, aber noch nicht mit anderen verrechnet (wie in Versionen vor 1.14)."""
    mehr = dict(mehr)
    land = mehr.pop("land", "Deutschland")
    return {"id": i, "nr": f"R-{i}", "fest": fest, "beginn": beginn,
            "ergebnis": berechne_reise(dt(beginn), dt(ende), land, P, **mehr)}


def gespeichert(reise):
    """Wie nach dem Festschreiben: festgeschrieben, Ergebnis so, wie es in der Datenbank steht."""
    return dict(reise, fest=True, ergebnis=json.loads(json.dumps(reise["ergebnis"])))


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
    assert "Am 04.03. ist bei R-1 (festgeschrieben) 11,20 € zu viel angesetzt" in hinweise(a)  # auch dort sichtbar
    assert a["ergebnis"]["summen"]["vma"] == 1400 + 2800 + 1400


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


# ---------------------------------------------------------------- Festgeschriebene Reisen (Review zu 1.20.0)

STRASSBURG = ("2026-03-02T20:00", "2026-03-03T09:00",
              {"land": "Frankreich – im Übrigen", "tage": {"2026-03-03": {"f": True}}})
KOPENHAGEN = ("2026-03-03T11:00", "2026-03-04T18:00", {"land": "Dänemark"})
KURZ_INLAND = ("2026-03-03T09:30", "2026-03-03T10:00", {})   # zwischen beiden Reisen


def zu_viel(*reisen):
    return [r["nr"] for r in reisen if "zu viel angesetzt" in hinweise(r)]


def test_kurze_reise_nach_festgeschriebenem_wechseltag_ohne_falsche_warnung():
    """Review 1: Frankreich, danach Dänemark korrekt festgeschrieben (zusammen 35 €). Eine halbstündige Inlandsreise
    dazwischen meldete „9,60 € zu viel“: Der schon verrechnete Differenzbetrag (14 €) hatte den maßgebenden Satz
    bestimmt – dann galt Frankreich statt Dänemark."""
    a, b = verrechnen(STRASSBURG, KOPENHAGEN, fest=(1,))
    a, b = gespeichert(a), gespeichert(b)
    assert tag(b, "2026-03-03")["brutto"] == 1400 and am([a, b], "2026-03-03") == 3500
    c = berechnet(3, *KURZ_INLAND, fest=False)
    verrechne_ueberschneidungen([a, b, c])
    assert am([a, b, c], "2026-03-03") == 3500 and tag(c, "2026-03-03")["betrag"] == 0
    assert zu_viel(a, b, c) == []
    c = gespeichert(c)   # auch danach festgeschrieben: alles bleibt ruhig
    verrechne_ueberschneidungen([a, b, c])
    assert zu_viel(a, b, c) == [] and am([a, b, c], "2026-03-03") == 3500


def test_gespeicherte_falsche_warnung_wird_neu_bestimmt():
    """Wurde die kurze Reise mit der falschen Warnung aus 1.20.0 festgeschrieben, verschwindet die Warnung."""
    a, b = verrechnen(STRASSBURG, KOPENHAGEN, fest=(1,))
    c = gespeichert(berechnet(3, *KURZ_INLAND))
    falsch = ("Am 03.03. ist bei R-1, R-2 (festgeschrieben) 9,60 € zu viel angesetzt: Die Mahlzeiten aller Reisen "
              "des Tages kürzen die eine Pauschale. Bitte R-1, R-2 stornieren und als Kopie neu erfassen.")
    c["ergebnis"]["warnungen"].append(falsch)
    tag(c, "2026-03-03")["hinweise"].append(falsch)
    verrechne_ueberschneidungen([gespeichert(a), gespeichert(b), c])
    assert "zu viel" not in hinweise(c)


def test_beide_unter_alter_version_festgeschrieben_warnen():
    """Review 2: Beide Reisen unter 1.19 festgeschrieben – Dänemark mit der ungekürzten Differenz von 14 €, zusammen
    39,40 € statt 35,00 €. Die Beträge bleiben, aber beide Reisen nennen den Fehler. Nach Storno und Kopie stimmt es."""
    a, b = berechnet(1, *STRASSBURG), berechnet(2, *KOPENHAGEN)
    tag(b, "2026-03-03").update(brutto=1400, betrag=1400, kuerzung=0,
                                verrechnet={"art": "differenz", "mit": [{"id": 1, "nr": "R-1"}]})
    summiere(b["ergebnis"])
    verrechne_ueberschneidungen([a, b])
    assert am([a, b], "2026-03-03") == 2540 + 1400
    text = ("Am 03.03. ist bei R-1, R-2 (festgeschrieben) 4,40 € zu viel angesetzt: Die Mahlzeiten aller Reisen des "
            "Tages kürzen die eine Pauschale. Bitte R-1, R-2 stornieren und als Kopie neu erfassen.")
    assert text in a["ergebnis"]["warnungen"] and text in b["ergebnis"]["warnungen"]
    kopie = berechnet(3, *KOPENHAGEN, fest=False)   # R-2 storniert, Kopie neu berechnet
    a = berechnet(1, *STRASSBURG)
    verrechne_ueberschneidungen([a, kopie])
    assert am([a, kopie], "2026-03-03") == 3500 and zu_viel(a, kopie) == []


def test_alte_version_ohne_verrechnung_zwei_pauschalen_am_wechseltag():
    """Vor Version 1.14 wurde der Wechseltag nicht verrechnet: 14 € bei beiden Reisen."""
    a = berechnet(1, "2026-03-02T07:00", "2026-03-04T12:00", {})
    b = berechnet(2, "2026-03-04T15:00", "2026-03-05T18:00", {})
    verrechne_ueberschneidungen([a, b])
    assert am([a, b], "2026-03-04") == 2800
    assert ("Am 04.03. ist bei R-1, R-2 (festgeschrieben) 14,00 € zu viel angesetzt: Je Kalendertag gibt es nur eine "
            "Pauschale." in hinweise(a)) and zu_viel(a, b) == ["R-1", "R-2"]


def test_alte_version_stunden_doppelt_gezaehlt():
    """Bis 1.19 wurden die Stunden zweier Reisen addiert: 08–13 und 10–15 Uhr ergaben 10 statt 7 Stunden."""
    a = berechnet(1, "2026-03-02T08:00", "2026-03-02T13:00", {})
    b = berechnet(2, "2026-03-02T10:00", "2026-03-02T15:00", {})
    tag(b, "2026-03-02").update(brutto=1400, betrag=1400,
                                verrechnet={"art": "zusammen", "mit": [{"id": 1, "nr": "R-1"}], "stunden": 10.0})
    summiere(b["ergebnis"])
    verrechne_ueberschneidungen([a, b])
    assert ("Am 02.03. ist bei R-2 (festgeschrieben) 14,00 € zu viel angesetzt: Die Reisen des Tages ergeben "
            "zusammen nicht mehr als 8 Stunden Abwesenheit. Bitte R-2 stornieren" in hinweise(a))


def test_richtig_festgeschriebene_reisen_bleiben_ohne_warnung():
    a, b = verrechnen(STRASSBURG, KOPENHAGEN, fest=(1,))
    a, b = gespeichert(a), gespeichert(b)
    verrechne_ueberschneidungen([a, b])
    assert am([a, b], "2026-03-03") == 3500 and zu_viel(a, b) == []
    a, b = verrechnen(("2026-03-02T07:00", "2026-03-02T12:00", {"tage": {"2026-03-02": {"m": True}}}),
                      ("2026-03-02T13:00", "2026-03-02T18:00", {}), fest=(1,))
    a, b = gespeichert(a), gespeichert(b)
    verrechne_ueberschneidungen([a, b])
    assert am([a, b], "2026-03-02") == 280 and zu_viel(a, b) == []


def test_berechtigte_warnung_bleibt_nach_dem_festschreiben():
    """Dänemark zuerst festgeschrieben (50 €), dann Frankreich mit Frühstück: Das Frühstück kürzt die eine Pauschale
    um 15 €, die steckt aber festgeschrieben bei R-2. Die Warnung bleibt, wenn beide festgeschrieben sind – einmal."""
    a, b = verrechnen(STRASSBURG, KOPENHAGEN, fest=(2,))
    text = "Am 03.03. ist bei R-2 (festgeschrieben) 15,00 € zu viel angesetzt"
    assert text in hinweise(a)
    a, b = gespeichert(a), gespeichert(b)
    verrechne_ueberschneidungen([a, b])
    assert am([a, b], "2026-03-03") == 5000
    for r in (a, b):
        assert sum(w.startswith(text) for w in r["ergebnis"]["warnungen"]) == 1
        assert sum(h.startswith(text) for h in tag(r, "2026-03-03")["hinweise"]) == 1


def test_offene_reise_traegt_am_wechseltag_hoechstens_ihren_satz():
    """Fehlt bei einer festgeschriebenen Reise der Wechseltag (Partner storniert), bekommt eine neue Inlandsreise am
    selben Tag nicht den französischen Satz, sondern ihren eigenen."""
    a = berechnet(1, "2026-03-02T20:00", "2026-03-03T09:00", {"land": "Frankreich – im Übrigen"})
    tag(a, "2026-03-03").update(brutto=0, betrag=0, verrechnet={"art": "wechsel", "mit": [{"id": 9, "nr": "R-9"}]})
    summiere(a["ergebnis"])
    b = berechnet(2, "2026-03-03T10:00", "2026-03-03T19:00", {}, fest=False)
    verrechne_ueberschneidungen([a, b])
    assert tag(b, "2026-03-03")["betrag"] == 1400 and "verrechnet" not in tag(b, "2026-03-03")


def test_festgeschriebene_reise_zeigt_warnung_auf_ihrer_seite(app):
    """R-1 ist schon festgeschrieben, als R-2 mit Abendessen am Wechseltag dazukommt. Beide Seiten nennen den Betrag;
    gespeichert bleibt R-1, wie es festgeschrieben wurde."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    zeitraum = {"von": "2026-03-01", "bis": "2026-03-31"}
    reise(erika, tag="2026-03-02", ende_tag="2026-03-04", beginn_zeit="07:00", ende_zeit="12:00")
    erika.post("/abrechnung/festschreiben", data=zeitraum)
    reise(erika, tag="2026-03-04", ende_tag="2026-03-05", beginn_zeit="15:00", ende_zeit="18:00",
          tage_json='{"2026-03-04": {"a": true}}')
    erika.post("/abrechnung/festschreiben", data=zeitraum)
    zeilen = db(app).execute("SELECT id, status, ergebnis_json FROM reisen ORDER BY id").fetchall()
    assert [z[1] for z in zeilen] == ["festgeschrieben", "festgeschrieben"]
    text = "Am 04.03. ist bei R-2026-001 (festgeschrieben) 11,20 € zu viel angesetzt"
    for z in zeilen:
        assert text in erika.get(f"/reise/{z[0]}").get_data(as_text=True)
    gespeichert_r1 = json.loads(zeilen[0][2])
    assert gespeichert_r1["summen"]["vma"] == 1400 + 2800 + 1400 and not gespeichert_r1["warnungen"]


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
    s = admin.get("/?jahr=2026").get_data(as_text=True)   # Übersicht: Hinweis an beiden Reisen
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
