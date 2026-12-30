"""Pauschalen 2027 (BMF-Schreiben vom 22.12.2026) und der Wechsel zwischen den Jahrestabellen.

- PauschPilot bringt die Tabellen 2026 und 2027 mit. Eine bestehende Installation bekommt 2027 beim nächsten Start;
  eine eigene Tabelle bleibt, nur die unveränderte Kopie des Vorjahres wird ersetzt.
- Das BMF hat 2027 Länder umbenannt (Belarus, Slowakei, Tschechien) und führt Paris, London, Athen, Riad und Djidda
  nicht mehr eigens. Jeder Reisetag rechnet mit dem Eintrag, der in seinem Jahr gilt – in beide Richtungen.
- Die Länderauswahl im Reiseformular richtet sich nach dem Jahr, in dem die Reise beginnt.
"""
import csv
import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest

from rk import create_app
from rk import db as rk_db
from rk.berechnung import UMBENANNT, Pauschalen, berechne_reise, heutiger_name, namen_des_landes
from rk.db import MITGELIEFERT, mitgelieferte_csv, pauschalen_lesen
from rk.dienste import alle_reisen, lade_pauschalen
from test_app import admin_einrichten, db, reise
from test_sicherung import einspielen, veraendert

DATEN = Path(__file__).resolve().parents[1] / "rk" / "daten"
PARIS = "Frankreich – Paris sowie Departements 77, 78, 91 bis 95"
LONDON = "Vereinigtes Königreich – London"
dt = datetime.fromisoformat


def tabelle(jahr):
    with open(DATEN / f"pauschalen_{jahr}.csv", encoding="utf-8", newline="") as f:
        return {(z["Land"], z["Ort"]): (int(z["24h"]), int(z["An-/Abreisetag"]), int(z["Übernachtung"]))
                for z in csv.DictReader(f, delimiter=";")}


def pauschalen():
    zeilen = []
    for jahr in (2026, 2027):
        for i, ((land, ort), (voll, teil, nacht)) in enumerate(tabelle(jahr).items()):
            zeilen.append({"jahr": jahr, "land": land, "ort": ort, "voll": voll, "teil": teil, "nacht": nacht,
                           "sortierung": i})
    for jahr in (2024, 2025):
        zeilen.append({"jahr": jahr, "land": "Deutschland", "ort": "", "voll": 28, "teil": 14, "nacht": 20})
    return Pauschalen(zeilen)


P = pauschalen()


def neu_starten(app):
    """Derselbe Datenordner, neu gestartet – wie nach einem Update."""
    return create_app(app.config["DATEN"])


def zeilen(app, jahr):
    return {(z["land"], z["ort"]): (z["voll"], z["teil"], z["nacht"]) for z in db(app).execute(
        "SELECT land, ort, voll, teil, nacht FROM pauschalen WHERE jahr = ?", (jahr,))}


# ---------------------------------------------------------------- die mitgelieferten Tabellen
def test_tabelle_2027_stichproben_aus_dem_bmf_schreiben():
    t = tabelle(2027)
    assert len(t) == 210 and t[("Deutschland", "")] == (28, 14, 20)
    for schluessel, werte in {
        ("Frankreich", ""): (66, 44, 214), ("Vereinigtes Königreich", ""): (86, 57, 286),
        ("Griechenland", ""): (47, 32, 144), ("Saudi-Arabien", ""): (60, 40, 251),
        ("Belarus", ""): (21, 14, 148), ("Slowakei", ""): (46, 31, 149), ("Tschechien", ""): (41, 28, 157),
        ("Luxemburg", ""): (50, 33, 242), ("Österreich", ""): (50, 33, 117), ("Schweiz", "im Übrigen"): (70, 47, 195),
        ("Schweiz", "Bern"): (82, 55, 195), ("Niederlande", ""): (58, 39, 167), ("Belgien", ""): (36, 24, 168),
        ("Dänemark", ""): (80, 53, 217), ("Island", ""): (104, 69, 323), ("Italien", "Rom"): (48, 32, 150),
        ("USA", "im Übrigen"): (57, 38, 209), ("USA", "New York City"): (87, 58, 415),
        ("USA", "San Francisco"): (106, 71, 359), ("USA", "Washington, D. C."): (72, 48, 342),
        ("Spanien", "Kanarische Inseln"): (36, 24, 103), ("Polen", "Warschau"): (40, 27, 143),
        ("Ägypten", ""): (26, 17, 182), ("Zypern", ""): (70, 47, 174), ("Côte d'Ivoire", ""): (60, 40, 171),
        ("São Tomé – Príncipe", ""): (36, 24, 147), ("Vatikanstaat", ""): (48, 32, 150),
    }.items():
        assert t[schluessel] == werte, schluessel
    # entfallen bzw. umbenannt
    for schluessel in (("Frankreich", "im Übrigen"), ("Vereinigtes Königreich", "London"), ("Griechenland", "Athen"),
                       ("Saudi-Arabien", "Riad"), ("Weißrussland", ""), ("Slowakische Republik", ""),
                       ("Tschechische Republik", "")):
        assert schluessel not in t and schluessel in tabelle(2026)


@pytest.mark.parametrize("jahr", sorted(MITGELIEFERT))
def test_mitgelieferte_tabellen_sind_in_ordnung(jahr):
    """Jede mitgelieferte CSV besteht die Prüfung des Imports; der Satz für An-/Abreise ist rund zwei Drittel."""
    geprueft = pauschalen_lesen(jahr, mitgelieferte_csv(jahr))
    assert len(geprueft) > 200 and geprueft[0][1:6] == ("Deutschland", "", 28, 14, 20)
    for _jahr, land, _ort, voll, teil, nacht, _hinweis, _nr in geprueft[1:]:
        assert abs(teil - voll * 2 / 3) <= 1 and nacht > 0, land
    # Länder mit Städten haben immer auch „im Übrigen“; kein Land steht zugleich mit und ohne Ort in der Tabelle
    orte_je_land = {}
    for _jahr, land, ort, *_ in geprueft:
        orte_je_land.setdefault(land, set()).add(ort)
    for land, orte in orte_je_land.items():
        assert orte == {""} or ("im Übrigen" in orte and "" not in orte), land
    # Länder, für die das BMF auf ein anderes Land verweist, und der Ersatz für alle übrigen
    assert {"Luxemburg", "Philippinen", "Trinidad und Tobago"} <= set(orte_je_land)


def test_umbenannte_laender_stehen_je_jahr_unter_einem_namen():
    for frueher, heute in UMBENANNT:
        assert (frueher, "") in tabelle(2026) and (heute, "") not in tabelle(2026)
        assert (heute, "") in tabelle(2027) and (frueher, "") not in tabelle(2027)
        assert namen_des_landes(heute) == [heute, frueher] and namen_des_landes(frueher) == [frueher, heute]
        assert heutiger_name(frueher) == heutiger_name(heute) == heute
    assert namen_des_landes("Österreich") == ["Österreich"] and heutiger_name("Österreich") == "Österreich"


# ---------------------------------------------------------------- neue und bestehende Installationen
def test_neue_installation_hat_beide_jahre(app):
    assert zeilen(app, 2026) == tabelle(2026) and zeilen(app, 2027) == tabelle(2027)
    assert zeilen(app, 2025) == {("Deutschland", ""): (28, 14, 20)}
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0] == 0
    admin = admin_einrichten(app)
    s = admin.get("/pauschalen?jahr=2027").get_data(as_text=True)
    assert "BMF-Schreiben vom 22.12.2026" in s and 'value="Tschechien"' in s and 'value="Belarus"' in s
    assert "BMF-Schreiben vom 05.12.2025" in admin.get("/pauschalen?jahr=2026").get_data(as_text=True)
    # ohne Angabe zeigt die Seite das neueste Jahr
    assert f"<h1>Pauschalen {max(MITGELIEFERT)}</h1>" in admin.get("/pauschalen").get_data(as_text=True)


def test_fehlende_mitgelieferte_datei_hindert_bestehende_installation_nicht_am_start(app, monkeypatch, capsys):
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.commit()
    echt = rk_db.mitgelieferte_csv

    def ohne_2027(jahr):
        if jahr == 2027:
            raise FileNotFoundError("pauschalen_2027.csv")
        return echt(jahr)

    monkeypatch.setattr(rk_db, "mitgelieferte_csv", ohne_2027)
    neu_starten(app)                                   # startet trotzdem
    assert zeilen(app, 2027) == {} and zeilen(app, 2026) == tabelle(2026)
    assert "Pauschalen 2027 ließen sich nicht einspielen" in capsys.readouterr().out
    monkeypatch.setattr(rk_db, "mitgelieferte_csv", echt)
    neu_starten(app)                                   # beim nächsten Start mit der Datei kommt 2027 nach
    assert zeilen(app, 2027) == tabelle(2027)


def test_bestehende_installation_bekommt_2027_beim_naechsten_start(app):
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")   # Stand vor dem Update: nur 2026
    con.execute("UPDATE pauschalen SET voll = 99, hinweis = 'eigener Wert' WHERE jahr = 2026 AND land = 'Albanien'")
    con.commit()
    vorher_2026 = zeilen(app, 2026)
    neu_starten(app)
    assert zeilen(app, 2027) == tabelle(2027)
    assert zeilen(app, 2026) == vorher_2026 and vorher_2026[("Albanien", "")][0] == 99   # 2026 bleibt, wie es war
    p = [dict(z) for z in db(app).execute("SELECT * FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'")]
    assert len(p) == 1 and p[0]["objekt"] == "2027" and p[0]["nutzer"] == "system"
    assert json.loads(p[0]["details"]) == {"zeilen": 210, "bmf_schreiben": "22.12.2026"}
    # ein weiterer Start ändert nichts mehr
    neu_starten(app)
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0] == 1


def test_eigene_tabelle_2027_bleibt_unveraendert(app):
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.commit()
    admin.post("/pauschalen/neues-jahr", data={"quelle": "2026", "ziel": "2027"})   # Kopie von 2026 …
    con.execute("UPDATE pauschalen SET voll = 55, teil = 37 WHERE jahr = 2027 AND land = 'Österreich'")  # … angepasst
    con.commit()
    vorher = zeilen(app, 2027)
    neu_starten(app)
    assert zeilen(app, 2027) == vorher and vorher[("Österreich", "")][:2] == (55, 37)
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0] == 0
    assert 'id="abweichung"' in admin.get("/pauschalen?jahr=2027").get_data(as_text=True)   # sichtbarer Hinweis
    assert ("Tschechien", "") not in vorher and ("Tschechische Republik", "") in vorher
    # Auch mit der eigenen Tabelle (alte Namen) rechnet eine Reise nach „Tschechien“ richtig
    with app.app_context():
        e = berechne_reise(dt("2027-01-12T07:00"), dt("2027-01-12T18:00"), "Tschechien", lade_pauschalen())
    assert e["summen"]["vma"] == 2100 and e["tage"][0]["land"] == "Tschechische Republik" and not e["warnungen"]


def test_unveraenderte_kopie_von_2026_wird_durch_2027_ersetzt(app):
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.commit()
    s = admin.post("/pauschalen/neues-jahr", data={"quelle": "2026", "ziel": "2027"},
                   follow_redirects=True).get_data(as_text=True)
    assert "Pauschalen 2027 als Kopie von 2026 angelegt" in s
    assert zeilen(app, 2027) == tabelle(2026)
    neu_starten(app)
    assert zeilen(app, 2027) == tabelle(2027)
    details = json.loads(db(app).execute(
        "SELECT details FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0])
    assert details == {"zeilen": 210, "bmf_schreiben": "22.12.2026", "ersetzt": "unveränderte Kopie von 2026"}


def test_kopie_einer_selbst_geaenderten_tabelle_2026_wird_ersetzt_eigene_laender_bleiben(app):
    """2026 von Hand geändert und ergänzt, dann „Neues Jahr als Kopie“: Auch diese Kopie enthält für 2027 nichts Eigenes."""
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.execute("UPDATE pauschalen SET voll = 99, teil = 66 WHERE jahr = 2026 AND land = 'Albanien'")
    con.execute("INSERT INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung) "
                "VALUES (2026, 'Atlantis', '', 40, 27, 100, 'eigenes Land', 999)")
    con.commit()
    admin.post("/pauschalen/neues-jahr", data={"quelle": "2026", "ziel": "2027"})
    assert zeilen(app, 2027) == zeilen(app, 2026) != tabelle(2026)
    neu_starten(app)
    erwartet = dict(tabelle(2027))
    erwartet[("Atlantis", "")] = (40, 27, 100)            # das selbst ergänzte Land bleibt auch 2027
    assert zeilen(app, 2027) == erwartet
    assert zeilen(app, 2027)[("Albanien", "")] == tabelle(2027)[("Albanien", "")]   # 2027 gilt der Satz des BMF
    assert zeilen(app, 2026)[("Albanien", "")][:2] == (99, 66)                      # 2026 bleibt, wie es war
    details = json.loads(db(app).execute(
        "SELECT details FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0])
    assert details == {"zeilen": 210, "bmf_schreiben": "22.12.2026", "ersetzt": "unveränderte Kopie von 2026",
                       "eigene_zeilen_behalten": 1}
    neu_starten(app)   # danach ist Ruhe
    assert db(app).execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0] == 1
    assert zeilen(app, 2027) == erwartet


def test_ersetzte_kopie_nennt_festgeschriebene_reisen_im_protokoll(app):
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.commit()
    admin.post("/pauschalen/neues-jahr", data={"quelle": "2026", "ziel": "2027"})
    reise(admin, tag="2027-01-05", ziel="Prag", land="Tschechische Republik")
    reise(admin, tag="2027-01-07", ziel="Brünn", land="Tschechische Republik")
    con.execute("UPDATE reisen SET status = 'festgeschrieben' WHERE beginn LIKE '2027-01-05%'")
    con.commit()
    neu_starten(app)
    details = json.loads(db(app).execute(
        "SELECT details FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone()[0])
    assert details["festgeschriebene_reisen_unveraendert"] == 1 and details["ersetzt"] == "unveränderte Kopie von 2026"


def test_abweichende_tabelle_hinweis_und_mitgelieferte_saetze_einsetzen(app):
    admin = admin_einrichten(app)
    s = admin.get("/pauschalen?jahr=2027").get_data(as_text=True)
    assert "Mitgeliefert sind für 2027" in s and 'id="abweichung"' not in s
    con = db(app)
    con.execute("UPDATE pauschalen SET voll = 55, teil = 37 WHERE jahr = 2027 AND land = 'Österreich'")
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027 AND land = 'Zypern'")
    con.execute("INSERT INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung) "
                "VALUES (2027, 'Atlantis', '', 40, 27, 100, '', 999)")
    con.execute("UPDATE pauschalen SET hinweis = 'nur ein anderer Hinweis' WHERE jahr = 2027 AND land = 'Albanien'")
    con.commit()
    s = admin.get("/pauschalen?jahr=2027").get_data(as_text=True)
    assert 'id="abweichung"' in s and "Mitgeliefert sind für 2027" not in s
    assert "unterscheidet sich davon in 3 Zeilen:\n    Atlantis, Zypern, Österreich." in s   # der Hinweistext zählt nicht
    assert "Mitgelieferte Sätze 2027 einsetzen" in s and "BMF-Schreiben vom 22.12.2026" in s
    # ohne mitgelieferte Tabelle (2028) und bei 2026 ohne Abweichung: kein Hinweis
    assert 'id="abweichung"' not in admin.get("/pauschalen?jahr=2026").get_data(as_text=True)
    s = admin.post("/pauschalen/mitgeliefert", data={"jahr": "2028"}, follow_redirects=True).get_data(as_text=True)
    assert "Für dieses Jahr sind keine Sätze mitgeliefert." in s
    # einsetzen
    s = admin.post("/pauschalen/mitgeliefert", data={"jahr": "2027"}, follow_redirects=True).get_data(as_text=True)
    assert "Die mitgelieferten Sätze 2027 (BMF-Schreiben vom 22.12.2026) sind eingesetzt – 210 Zeilen." in s
    assert 'id="abweichung"' not in s and "Mitgeliefert sind für 2027" in s
    assert zeilen(app, 2027) == tabelle(2027)
    p = dict(db(app).execute("SELECT * FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'").fetchone())
    assert p["nutzer"] == "admin" and json.loads(p["details"])["ersetzt"] == "eigene Tabelle, auf Wunsch"


def test_mitgelieferte_saetze_einsetzen_nur_fuer_unternehmer(app):
    from test_app import als, mitarbeiter_anlegen
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    con = db(app)
    con.execute("UPDATE pauschalen SET voll = 55, teil = 37 WHERE jahr = 2027 AND land = 'Österreich'")
    con.commit()
    erika = als(app, "erika")
    assert erika.post("/pauschalen/mitgeliefert", data={"jahr": "2027"}).status_code in (302, 403)
    assert zeilen(app, 2027)[("Österreich", "")][:2] == (55, 37)
    assert app.test_client().post("/pauschalen/mitgeliefert", data={"jahr": "2027"}).status_code in (302, 400, 401, 403)
    assert zeilen(app, 2027)[("Österreich", "")][:2] == (55, 37)


def test_aeltere_sicherung_bekommt_2027_beim_wiederherstellen(app, tmp_path):
    """Eine Sicherung aus der Zeit vor dem Update (nur 2026) hat nach dem Wiederherstellen auch die Tabelle 2027."""
    admin = admin_einrichten(app)
    reise(admin, tag="2026-12-15", ziel="Prag", land="Tschechische Republik")
    alt = veraendert(app, tmp_path, admin, sql="DELETE FROM pauschalen WHERE jahr = 2027; "
                     "UPDATE pauschalen SET voll = 99 WHERE jahr = 2026 AND land = 'Albanien';")
    antwort = einspielen(admin, alt)
    assert antwort.status_code == 302
    assert zeilen(app, 2027) == tabelle(2027)
    assert zeilen(app, 2026)[("Albanien", "")][0] == 99          # eigene Werte der Sicherung bleiben
    assert db(app).execute("SELECT COUNT(*) FROM reisen").fetchone()[0] == 1
    p = [dict(z) for z in db(app).execute("SELECT * FROM protokoll WHERE aktion = 'Pauschalen mitgeliefert'")]
    assert len(p) == 1 and p[0]["objekt"] == "2027" and p[0]["nutzer"] == "system"


def test_beschaedigte_mitgelieferte_datei(app, monkeypatch, capsys):
    """Auch eine Datei, an der das CSV-Lesen scheitert, hält den Start nicht auf; Sicherungen lassen sich weiter prüfen."""
    import csv as csv_modul
    from rk import sicherung
    con = db(app)
    con.execute("DELETE FROM pauschalen WHERE jahr = 2027")
    con.commit()
    echt = rk_db.mitgelieferte_csv

    def kaputt(jahr):
        if jahr == 2027:
            raise csv_modul.Error("field larger than field limit")
        return echt(jahr)

    monkeypatch.setattr(rk_db, "mitgelieferte_csv", kaputt)
    neu_starten(app)
    assert zeilen(app, 2027) == {} and "ließen sich nicht einspielen" in capsys.readouterr().out
    monkeypatch.setattr(rk_db, "mitgelieferte_csv", lambda jahr: (_ for _ in ()).throw(FileNotFoundError(jahr)))
    spalten, _indizes = sicherung._referenz()            # Vergleichs-Datenbank braucht die Tabellen nicht
    assert "pauschalen" in spalten


def test_importierte_datei_von_der_website_bleibt(app):
    """Wer die Import-Datei 2027 selbst einliest (auch mit BOM und Windows-Zeilenenden), hat danach dieselbe Tabelle."""
    import io
    admin = admin_einrichten(app)
    text = mitgelieferte_csv(2027).replace("\n", "\r\n").encode("utf-8-sig")
    s = admin.post("/pauschalen/import", data={"jahr": "2027", "datei": (io.BytesIO(text), "pauschalen-2027.csv")},
                   content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "210 Zeilen für 2027 importiert" in s
    assert zeilen(app, 2027) == tabelle(2027)
    neu_starten(app)
    assert zeilen(app, 2027) == tabelle(2027)


# ---------------------------------------------------------------- rechnen über die Jahre
def satz(jahr, land):
    s = P.get(jahr, land)
    return s.voll // 100, s.teil // 100, s.nacht // 100, s.land, s.jahr, s.hinweise


@pytest.mark.parametrize("jahr, land, erwartet, eintrag", [
    # umbenannte Länder: in jedem Jahr unter dem Namen, der dort gilt – ohne Hinweis
    (2026, "Tschechien", (32, 21, 77), "Tschechische Republik"),
    (2027, "Tschechische Republik", (41, 28, 157), "Tschechien"),
    (2026, "Slowakei", (33, 22, 121), "Slowakische Republik"),
    (2027, "Slowakische Republik", (46, 31, 149), "Slowakei"),
    (2026, "Belarus", (21, 14, 148), "Weißrussland"),
    (2027, "Weißrussland", (21, 14, 148), "Belarus"),
    # „im Übrigen“ ist ab 2027 das ganze Land – derselbe Satz, kein Hinweis
    (2027, "Frankreich – im Übrigen", (66, 44, 214), "Frankreich"),
    (2027, "Vereinigtes Königreich – im Übrigen", (86, 57, 286), "Vereinigtes Königreich"),
    (2027, "Griechenland – im Übrigen", (47, 32, 144), "Griechenland"),
    (2027, "Saudi-Arabien – im Übrigen", (60, 40, 251), "Saudi-Arabien"),
    # unverändert aufgebaute Länder
    (2026, "USA – New York City", (66, 44, 308), "USA – New York City"),
    (2027, "USA – New York City", (87, 58, 415), "USA – New York City"),
    (2027, "USA – im Übrigen", (57, 38, 209), "USA – im Übrigen"),
    (2026, "Frankreich – im Übrigen", (53, 36, 105), "Frankreich – im Übrigen"),
    (2026, PARIS, (58, 39, 159), PARIS),
    (2027, "Deutschland", (28, 14, 20), "Deutschland"),
    (2027, "São Tomé – Príncipe", (36, 24, 147), "São Tomé – Príncipe"),
])
def test_eintrag_im_jahr_ohne_hinweis(jahr, land, erwartet, eintrag):
    voll, teil, nacht, verwendet, tab_jahr, hinweise = satz(jahr, land)
    assert (voll, teil, nacht) == erwartet and verwendet == eintrag and tab_jahr == jahr
    assert hinweise == []


@pytest.mark.parametrize("land, erwartet, eintrag", [
    (PARIS, (66, 44, 214), "Frankreich"),
    (LONDON, (86, 57, 286), "Vereinigtes Königreich"),
    ("Griechenland – Athen", (47, 32, 144), "Griechenland"),
    ("Saudi-Arabien – Riad", (60, 40, 251), "Saudi-Arabien"),
    ("Saudi-Arabien – Djidda", (60, 40, 251), "Saudi-Arabien"),
])
def test_stadt_ohne_eigenen_satz_ab_2027_bekommt_den_satz_des_landes(land, erwartet, eintrag):
    voll, teil, nacht, verwendet, tab_jahr, hinweise = satz(2027, land)
    assert (voll, teil, nacht) == erwartet and verwendet == eintrag and tab_jahr == 2027
    assert hinweise == [f"„{land}“ hat 2027 keinen eigenen Satz – es gilt der Satz für „{eintrag}“."]


@pytest.mark.parametrize("land, erwartet", [
    ("Frankreich", (53, 36, 105)), ("Vereinigtes Königreich", (52, 35, 99)),
    ("Griechenland", (36, 24, 150)), ("Saudi-Arabien", (56, 37, 181)),
])
def test_land_ohne_ort_rechnet_2026_mit_im_uebrigen(land, erwartet):
    voll, teil, nacht, verwendet, tab_jahr, hinweise = satz(2026, land)
    assert (voll, teil, nacht) == erwartet and verwendet == f"{land} – im Übrigen" and tab_jahr == 2026
    assert len(hinweise) == 1 and hinweise[0].startswith(f"2026 gelten für {land} Sätze je Ort – gerechnet mit")


def test_jeder_eintrag_findet_sich_im_anderen_jahr():
    """Kein Eintrag weicht beim Jahreswechsel auf die Tabelle eines anderen Jahres oder auf Luxemburg aus."""
    for von, nach in ((2026, 2027), (2027, 2026)):
        for schluessel in P.tabelle[von]:
            s = P.get(nach, schluessel)
            assert s.jahr == nach and s.land in P.tabelle[nach], (von, nach, schluessel)
            assert not any("Luxemburg" in h or "noch keine" in h for h in s.hinweise), (schluessel, s.hinweise)


def test_andere_wege_bleiben_wie_bisher():
    # Land, das in keiner Tabelle steht: Satz für Luxemburg des Jahres
    assert satz(2026, "Atlantis")[:4] == (63, 42, 139, "Luxemburg") and satz(2027, "Atlantis")[:4] == (50, 33, 242, "Luxemburg")
    # Zuordnung laut BMF
    voll, teil, _nacht, verwendet, _jahr, hinweise = satz(2027, "Grenada")
    assert (voll, teil, verwendet) == (66, 44, "Trinidad und Tobago") and "laut BMF" in hinweise[0]
    # Jahr ohne Tabelle: Vorjahr mit Hinweis – auch für umbenannte Länder und Städte ohne eigenen Satz
    voll, teil, _nacht, verwendet, tab_jahr, hinweise = satz(2028, "Tschechische Republik")
    assert (voll, teil, verwendet, tab_jahr) == (41, 28, "Tschechien", 2027)
    assert hinweise == ["Für 2028 ist noch keine Pauschalentabelle angelegt – Werte aus 2027 verwendet. "
                        "Bitte unter „Pauschalen“ die Tabelle 2028 importieren oder anlegen."]
    voll, teil, _nacht, verwendet, tab_jahr, hinweise = satz(2028, PARIS)
    assert (voll, teil, verwendet, tab_jahr) == (66, 44, "Frankreich", 2027) and len(hinweise) == 2
    # Jahr vor der ersten Auslandstabelle: die früheste
    assert satz(2025, "Österreich")[:5] == (50, 33, 117, "Österreich", 2026)
    assert satz(2025, "Tschechien")[:5] == (32, 21, 77, "Tschechische Republik", 2026)


@pytest.mark.parametrize("land, tage, summe", [
    ("Tschechische Republik", [(2100, "Tschechische Republik"), (3200, "Tschechische Republik"),
                               (4100, "Tschechien"), (2800, "Tschechien")], 12200),
    ("Tschechien", [(2100, "Tschechische Republik"), (3200, "Tschechische Republik"),
                    (4100, "Tschechien"), (2800, "Tschechien")], 12200),
    (PARIS, [(3900, PARIS), (5800, PARIS), (6600, "Frankreich"), (4400, "Frankreich")], 20700),
    (LONDON, [(4400, LONDON), (6600, LONDON), (8600, "Vereinigtes Königreich"),
              (5700, "Vereinigtes Königreich")], 25300),
    ("Deutschland", [(1400, "Deutschland"), (2800, "Deutschland"), (2800, "Deutschland"), (1400, "Deutschland")], 8400),
])
def test_reise_ueber_den_jahreswechsel(land, tage, summe):
    e = berechne_reise(dt("2026-12-30T08:00"), dt("2027-01-02T18:00"), land, P)
    assert [(t["brutto"], t["land"]) for t in e["tage"]] == tage
    assert e["summen"]["vma"] == summe
    assert all(t["land_gewaehlt"] == land for t in e["tage"])


def test_land_je_tag_ueber_den_jahreswechsel_mit_mahlzeit_und_nacht():
    e = berechne_reise(dt("2026-12-30T08:00"), dt("2027-01-02T18:00"), "Deutschland", P, laender_tageweise=True,
                       uebernachtung_erlaubt=True,
                       tage={"2026-12-30": {"land": "Tschechien"},
                             "2026-12-31": {"land": PARIS, "f": True, "u": True},
                             "2027-01-01": {"land": PARIS, "m": True, "u": True}})
    assert [t["land"] for t in e["tage"]] == ["Tschechische Republik", PARIS, "Frankreich", "Deutschland"]
    assert [t["brutto"] for t in e["tage"]] == [2100, 5800, 6600, 1400]
    assert [t["kuerzung"] for t in e["tage"]] == [0, 1160, 2640, 0]        # 20 % von 58 €, 40 % von 66 €
    assert [t["nacht"] for t in e["tage"]] == [0, 15900, 21400, 0]         # Paris 2026, Frankreich 2027
    assert all(isinstance(t[k], int) for t in e["tage"] for k in ("brutto", "kuerzung", "nacht", "betrag"))
    assert e["summen"]["vma"] == 2100 + 5800 - 1160 + 6600 - 2640 + 1400


def test_eintrag_der_kein_text_ist_bekommt_wie_bisher_den_satz_fuer_luxemburg():
    """Aus einer beschädigten Sicherung kann in den Tagesangaben ein Land stehen, das kein Text ist."""
    for unsinn in (None, 5, 3.5):
        s = P.get(2027, unsinn)
        assert (s.voll, s.teil, s.land) == (5000, 3300, "Luxemburg") and "Luxemburg" in s.hinweise[0]


def test_mahlzeiten_und_nacht_nach_dem_satz_des_jahres():
    """Frühstück kürzt um 20 % des 24-Stunden-Satzes, der am Reisetag gilt; die Nacht zählt mit dem Satz ihres Tages."""
    e = berechne_reise(dt("2026-12-30T08:00"), dt("2027-01-02T18:00"), "Tschechien", P, fruehstueck_inkl=True,
                       tage={"2026-12-31": {"u": True}, "2027-01-01": {"u": True}}, uebernachtung_erlaubt=True)
    assert [t["kuerzung"] for t in e["tage"]] == [0, 640, 820, 820]   # 20 % von 32 € bzw. 41 €
    assert [t["nacht"] for t in e["tage"]] == [0, 7700, 15700, 0]


# ---------------------------------------------------------------- Länderauswahl im Formular
def test_laenderauswahl_richtet_sich_nach_dem_reisejahr():
    l26, l27 = P.laender_fuer(2026), P.laender_fuer(2027)
    assert PARIS in l26 and LONDON in l26 and "Tschechische Republik" in l26 and "Weißrussland" in l26
    assert "Tschechien" not in l26 and "Frankreich" not in l26 and "Belarus" not in l26
    assert {"Tschechien", "Slowakei", "Belarus", "Frankreich", "Vereinigtes Königreich", "Griechenland"} <= set(l27)
    assert not {PARIS, LONDON, "Tschechische Republik", "Weißrussland", "Frankreich – im Übrigen"} & set(l27)
    assert "Grenada" in l26 and "Grenada" in l27 and l26[0] == l27[0] == "Deutschland"
    assert len(l26) == len(set(l26)) and len(l27) == len(set(l27))
    assert l27.index("Barbados") < l27.index("Belarus") < l27.index("Belgien")
    # Jahre ohne eigene Auslandstabelle: 2028 nimmt 2027, 2025 und früher nehmen 2026, ohne Jahr gilt die neueste
    assert P.laender_fuer(2028) == l27 and P.laender_fuer(None) == l27 and P.laender_fuer() == l27
    assert P.laender_fuer(2025) == l26 and P.laender_fuer(2020) == l26
    assert (P.auswahl_jahr(2025), P.auswahl_jahr(2026), P.auswahl_jahr(2027), P.auswahl_jahr(2030)) == (2026, 2026, 2027, 2027)
    nur_inland = Pauschalen([{"jahr": 2025, "land": "Deutschland", "ort": "", "voll": 28, "teil": 14, "nacht": 20}])
    assert nur_inland.laender_fuer(2027) == ["Deutschland"] and Pauschalen([]).laender_fuer(2027) == ["Deutschland"]


def berechnen(client, land, beginn="2027-01-12", ende=None, **mehr):
    daten = {"beginn_datum": beginn, "beginn_zeit": "06:00", "ende_datum": ende or beginn, "ende_zeit": "20:00",
             "ziel": "Kunde", "land": land, "anlass": "Termin", "tage_json": "{}"}
    daten.update(mehr)
    return client.post("/api/berechnen", data=daten).get_json()


def test_berechnung_liefert_auswahl_und_eintrag_des_reisejahres(app):
    admin = admin_einrichten(app)
    j = berechnen(admin, "Tschechische Republik", "2027-01-12")
    assert j["ok"] and j["land"] == "Tschechien" and "Tschechien" in j["laender"] and PARIS not in j["laender"]
    assert j["summen"]["vma"] == "28,00 €" and j["tage"][0]["land"] == "Tschechien" and j["warnungen"] == []
    j = berechnen(admin, "Tschechien", "2026-12-15")
    assert j["land"] == "Tschechische Republik" and PARIS in j["laender"] and "Tschechien" not in j["laender"]
    assert j["summen"]["vma"] == "21,00 €" and j["tage"][0]["land"] == "Tschechische Republik"
    j = berechnen(admin, PARIS, "2027-01-12")
    assert j["land"] == "Frankreich" and j["summen"]["vma"] == "44,00 €"
    assert j["warnungen"] == [f"„{PARIS}“ hat 2027 keinen eigenen Satz – es gilt der Satz für „Frankreich“."]
    j = berechnen(admin, "Frankreich", "2026-12-15")
    assert j["land"] == "Frankreich – im Übrigen" and j["summen"]["vma"] == "36,00 €" and len(j["warnungen"]) == 1
    # über den Jahreswechsel: Auswahl des Jahres, in dem die Reise beginnt
    j = berechnen(admin, LONDON, "2026-12-30", "2027-01-02")
    assert j["land"] == LONDON and LONDON in j["laender"]
    assert [t["land"] for t in j["tage"]] == [LONDON, LONDON, "Vereinigtes Königreich", "Vereinigtes Königreich"]
    # Länder ohne eigene Zeile und unbekannte Einträge bleiben stehen
    assert berechnen(admin, "Grenada")["land"] == "Grenada" and berechnen(admin, "Atlantis")["land"] == "Atlantis"
    assert berechnen(admin, "Deutschland")["land"] == "Deutschland"


def test_formular_zeigt_die_auswahl_des_reisejahres(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-12-15", ziel="Prag", land="Tschechische Republik")
    reise(admin, tag="2027-01-12", ziel="Prag", land="Tschechische Republik")   # alter Eintrag, Reise im neuen Jahr
    reise(admin, tag="2027-01-13", ziel="Paris", land=PARIS)
    ids = {z["beginn"][:10]: z["id"] for z in db(app).execute("SELECT id, beginn FROM reisen")}
    with app.app_context():
        erg = {x["daten"]["beginn"][:10]: x["ergebnis"] for x in alle_reisen()}
    assert erg["2026-12-15"]["summen"]["vma"] == 2100 and erg["2027-01-12"]["summen"]["vma"] == 2800
    assert erg["2027-01-13"]["summen"]["vma"] == 4400 and erg["2027-01-13"]["tage"][0]["land"] == "Frankreich"
    s26 = admin.get(f"/reise/{ids['2026-12-15']}").get_data(as_text=True)
    assert '<option value="Tschechische Republik" selected>' in s26 and '<option value="Tschechien"' not in s26
    assert f'<option value="{PARIS}"' in s26
    s27 = admin.get(f"/reise/{ids['2027-01-12']}").get_data(as_text=True)
    # der gespeicherte Eintrag bleibt stehen (zusätzlich zur Auswahl 2027), gerechnet wird mit „Tschechien“
    assert '<option value="Tschechische Republik" selected>' in s27 and '<option value="Tschechien" >' in s27
    assert f'<option value="{PARIS}"' not in s27
    # neue Reise: Auswahl des laufenden Jahres
    neu = admin.get("/reise/neu").get_data(as_text=True)
    with app.app_context():
        heute = lade_pauschalen().laender_fuer(date.today().year)
    assert all(f'<option value="{land}"' in neu for land in heute[:30])
    # Vorlage aus einem anderen Jahr: das Land steht auf dem Eintrag, der heute gilt
    with app.app_context():
        p = lade_pauschalen()
        erwartet = p.schluessel_im_jahr(p.auswahl_jahr(date.today().year), "Tschechische Republik")
    vorlage = admin.get(f"/reise/neu?vorlage={ids['2026-12-15']}").get_data(as_text=True)
    assert f'<option value="{erwartet}" selected>' in vorlage


def test_statistik_zaehlt_umbenannte_laender_zusammen(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-12-15", ziel="Prag", land="Tschechische Republik")
    reise(admin, tag="2027-01-12", ziel="Prag", land="Tschechien")
    con = db(app)
    con.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES ('wj_beginn_monat', '7')")
    con.commit()
    s = admin.get("/statistik?jahr=2026").get_data(as_text=True)   # Wirtschaftsjahr Juli 2026 bis Juni 2027: beide Reisen
    assert "Statistik 2026/27" in s
    # eine Zeile „Tschechien“ mit 21 € (2026) + 28 € (2027) an zwei Tagen – keine zweite unter dem alten Namen
    assert 'data-titel="Tschechien"' in s and 'data-titel="Tschechische Republik"' not in s
    assert re.search(r'data-titel="Tschechien" data-zeilen=\'\[\["49,00\xa0€", "2 Tage"', s) or \
        re.search(r'data-titel="Tschechien"[^>]*49,00[^>]*2 Tage', s), s[s.find('data-titel="Tschechien"'):][:200]
