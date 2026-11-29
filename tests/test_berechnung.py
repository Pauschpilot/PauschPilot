import csv
from datetime import datetime
from pathlib import Path

from rk.berechnung import Pauschalen, berechne_reise, verrechne_ueberschneidungen

CSV = Path(__file__).resolve().parents[1] / "rk" / "daten" / "pauschalen_2026.csv"


def lade():
    zeilen = []
    with open(CSV, encoding="utf-8") as f:
        for i, z in enumerate(csv.DictReader(f, delimiter=";")):
            zeilen.append({"jahr": 2026, "land": z["Land"], "ort": z["Ort"], "voll": z["24h"],
                           "teil": z["An-/Abreisetag"], "nacht": z["Übernachtung"], "sortierung": i})
    zeilen.append({"jahr": 2025, "land": "Deutschland", "ort": "", "voll": 28, "teil": 14, "nacht": 20})
    return Pauschalen(zeilen)


P = lade()
dt = datetime.fromisoformat


def test_eintaegig_ueber_8_stunden():
    e = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-02T16:30"), "Deutschland", P)
    assert e["summen"]["vma"] == 1400


def test_eintaegig_genau_8_stunden_keine_pauschale():
    e = berechne_reise(dt("2026-03-02T08:00"), dt("2026-03-02T16:00"), "Deutschland", P)
    assert e["summen"]["vma"] == 0


def test_dreitaegig_mit_hotelfruehstueck():
    e = berechne_reise(dt("2026-03-02T06:00"), dt("2026-03-04T19:00"), "Deutschland", P,
                       fruehstueck_inkl=True)
    # 14 + 28 + 14 = 56; Frühstück an Tag 2 und 3: je 5,60 -> 56 - 11,20 = 44,80
    assert e["summen"]["brutto"] == 5600
    assert e["summen"]["kuerzung"] == 1120
    assert e["summen"]["vma"] == 4480


def test_kuerzung_nie_unter_null():
    e = berechne_reise(dt("2026-03-02T06:00"), dt("2026-03-03T19:00"), "Deutschland", P,
                       tage={"2026-03-03": {"f": True, "m": True, "a": True}})
    # Abreisetag 14 € - (5,60 + 11,20 + 11,20) -> 0
    assert e["tage"][1]["betrag"] == 0
    assert e["tage"][1]["kuerzung"] == 1400


def test_mitternacht_ohne_uebernachtung():
    e = berechne_reise(dt("2026-03-02T17:00"), dt("2026-03-03T03:00"), "Deutschland", P,
                       ohne_uebernachtung=True)
    assert e["summen"]["vma"] == 1400
    assert e["tage"][0]["art"] == "mitternacht"  # 7 Std. am 1. Tag, 3 Std. am 2. Tag
    assert e["tage"][1]["brutto"] == 0


def test_ausland_oesterreich():
    e = berechne_reise(dt("2026-05-04T05:00"), dt("2026-05-06T21:00"), "Österreich", P)
    assert e["summen"]["vma"] == 3300 + 5000 + 3300


def test_ausland_kuerzung_vom_landessatz():
    e = berechne_reise(dt("2026-05-04T05:00"), dt("2026-05-05T21:00"), "USA – New York City", P,
                       tage={"2026-05-05": {"f": True}})
    # Frühstück 20 % von 66 € = 13,20 -> 44 - 13,20 = 30,80
    assert e["tage"][1]["betrag"] == 3080


def test_laender_tageweise():
    e = berechne_reise(dt("2026-05-04T05:00"), dt("2026-05-06T21:00"), "Schweiz – im Übrigen", P,
                       laender_tageweise=True, tage={"2026-05-06": {"land": "Österreich"}})
    assert e["tage"][2]["betrag"] == 3300


def test_unbekanntes_land_luxemburg():
    e = berechne_reise(dt("2026-05-04T05:00"), dt("2026-05-04T21:00"), "Atlantis", P)
    assert e["summen"]["vma"] == 4200
    assert any("Luxemburg" in w for w in e["warnungen"])


def test_kilometer():
    e = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-02T18:00"), "Deutschland", P, km=123.5)
    assert e["summen"]["fahrt"] == 3705


def test_uebernachtung_nur_arbeitnehmer():
    e = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-04T18:00"), "Deutschland", P,
                       naechte_pauschal=2)
    assert e["summen"]["uebernachtung"] == 0
    e = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-04T18:00"), "Deutschland", P,
                       naechte_pauschal=2, uebernachtung_erlaubt=True)
    assert e["summen"]["uebernachtung"] == 4000


def test_jahr_ohne_tabelle_nimmt_vorjahr_mit_hinweis():
    e = berechne_reise(dt("2027-01-12T07:00"), dt("2027-01-12T18:00"), "Frankreich – im Übrigen", P)
    assert e["summen"]["vma"] == 3600
    assert e["warnungen"]


def test_rueckreise_und_neue_anreise_am_selben_tag():
    a = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-04T12:00"), "Deutschland", P)
    b = berechne_reise(dt("2026-03-04T15:00"), dt("2026-03-05T18:00"), "Deutschland", P)
    reisen = [{"id": 1, "nr": "R-1", "fest": False, "beginn": "2026-03-02T07:00", "ergebnis": a},
              {"id": 2, "nr": "R-2", "fest": False, "beginn": "2026-03-04T15:00", "ergebnis": b}]
    verrechne_ueberschneidungen(reisen)
    assert a["summen"]["vma"] == 5600
    assert b["summen"]["vma"] == 1400  # 04.03. nur einmal
    assert b["tage"][0]["verrechnet"] == {"art": "wechsel", "mit": [{"id": 1, "nr": "R-1"}]}
    assert "verrechnet" not in a["tage"][-1]


def test_zwei_kurze_reisen_am_selben_tag_zusammengerechnet():
    a = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-02T12:00"), "Deutschland", P)
    b = berechne_reise(dt("2026-03-02T13:00"), dt("2026-03-02T18:00"), "Deutschland", P)
    reisen = [{"id": 1, "nr": "R-1", "fest": False, "beginn": "2026-03-02T07:00", "ergebnis": a},
              {"id": 2, "nr": "R-2", "fest": False, "beginn": "2026-03-02T13:00", "ergebnis": b}]
    verrechne_ueberschneidungen(reisen)
    assert a["summen"]["vma"] + b["summen"]["vma"] == 1400
    assert b["tage"][0]["verrechnet"] == {"art": "zusammen", "mit": [{"id": 1, "nr": "R-1"}], "stunden": 10.0}


def test_uebernachtung_je_nacht_mit_landespauschale():
    """Nacht nach einem Tag = Land dieses Tages (Mo DE, Di BE, Mi NL, Do Rückreise).
    Do = Deutschland ist hier nur Testeingabe: Am Rückreisetag gilt der Satz des letzten Tätigkeitsorts im Ausland –
    PauschPilot weist darauf hin."""
    tage = {"2026-11-09": {"land": "Deutschland", "u": True},
            "2026-11-10": {"land": "Belgien", "u": True},
            "2026-11-11": {"land": "Niederlande", "u": True},
            "2026-11-12": {"land": "Deutschland", "u": True}}  # letzter Tag: keine Nacht danach
    e = berechne_reise(dt("2026-11-09T07:00"), dt("2026-11-12T17:00"), "Deutschland", P, tage=tage,
                       laender_tageweise=True, uebernachtung_erlaubt=True)
    assert [t["nacht"] for t in e["tage"]] == [2000, 14100, 16700, 0]
    assert e["summen"]["uebernachtung"] == 2000 + 14100 + 16700 and e["naechte"] == 3
    assert [t["nacht_moeglich"] for t in e["tage"]] == [True, True, True, False]
    assert any("Rückreisetag aus dem Ausland (12.11.)" in w for w in e["warnungen"])


def test_uebernachtung_einzelne_naechte_und_ganze_reise_im_ausland():
    tage = {"2026-11-10": {"u": True}}
    e = berechne_reise(dt("2026-11-09T07:00"), dt("2026-11-12T17:00"), "Belgien", P, tage=tage,
                       uebernachtung_erlaubt=True)
    assert e["summen"]["uebernachtung"] == 14100 and e["naechte"] == 1


def test_uebernachtung_altbestand_anzahl():
    """Bis Version 1.8 gab es nur die Anzahl – sie gilt ab der ersten Nacht, mit dem Land je Nacht."""
    tage = {"2026-11-10": {"land": "Belgien"}}
    e = berechne_reise(dt("2026-11-09T07:00"), dt("2026-11-12T17:00"), "Deutschland", P, tage=tage,
                       laender_tageweise=True, naechte_pauschal=2, uebernachtung_erlaubt=True)
    assert e["summen"]["uebernachtung"] == 2000 + 14100
    # einzeln angehakte Nächte haben Vorrang vor der alten Anzahl
    tage["2026-11-11"] = {"u": True}
    e = berechne_reise(dt("2026-11-09T07:00"), dt("2026-11-12T17:00"), "Deutschland", P, tage=tage,
                       laender_tageweise=True, naechte_pauschal=2, uebernachtung_erlaubt=True)
    assert e["summen"]["uebernachtung"] == 2000


def test_uebernachtung_nicht_ohne_uebernachtung_ueber_mitternacht():
    e = berechne_reise(dt("2026-03-02T18:00"), dt("2026-03-03T05:00"), "Deutschland", P,
                       ohne_uebernachtung=True, tage={"2026-03-02": {"u": True}}, uebernachtung_erlaubt=True)
    assert e["summen"]["uebernachtung"] == 0


def test_bmf_zuordnung_karibik_bekommt_satz_von_trinidad():
    """Laut BMF gilt der Satz für Trinidad und Tobago auch für Grenada & Co. – nicht der für Luxemburg."""
    grenada, trinidad = P.get(2026, "Grenada"), P.get(2026, "Trinidad und Tobago")
    assert (grenada.voll, grenada.teil, grenada.nacht) == (trinidad.voll, trinidad.teil, trinidad.nacht) == (6600, 4400, 20300)
    assert grenada.land == "Trinidad und Tobago"
    assert grenada.hinweise[0] == "Für „Grenada“ gilt laut BMF der Satz für Trinidad und Tobago."
    assert not any("Luxemburg" in h for h in grenada.hinweise)


def test_bmf_zuordnung_mikronesien_bekommt_satz_der_philippinen():
    e = berechne_reise(dt("2026-05-04T08:00"), dt("2026-05-06T18:00"), "Mikronesien", P,
                       fruehstueck_inkl=True)
    # Philippinen 41 € / 28 €: 28 + 41 + 28 = 97 €, Frühstück an Tag 2 und 3 je 20 % von 41 € = 8,20 €
    assert e["summen"]["brutto"] == 9700
    assert e["summen"]["kuerzung"] == 1640
    assert all(t["land"] == "Philippinen" for t in e["tage"])
    assert any("Mikronesien" in w and "Philippinen" in w for w in e["warnungen"])
    assert not any("Luxemburg" in w for w in e["warnungen"])


def test_unbekanntes_land_weiter_luxemburg():
    satz = P.get(2026, "Atlantis")
    assert satz.land == "Luxemburg" and satz.voll == 6300


def test_laenderauswahl_mit_bmf_zuordnungen():
    liste = P.laender(2026)
    ohne = P.laender(2026, zuordnungen=False)
    assert len(liste) == len(ohne) + 9
    assert liste[0] == "Deutschland"
    # alphabetisch zwischen den Ländern der Tabelle
    assert liste.index("Angola") < liste.index("Antigua und Barbuda") < liste.index("Argentinien")
    assert liste.index("Dänemark") < liste.index("Dominica") < liste.index("Dominikanische Republik")
    assert liste.index("Guinea-Bissau") < liste.index("Guyana") < liste.index("Honduras")
    assert liste.index("Südsudan") < liste.index("Suriname") < liste.index("Tadschikistan")
    assert liste.index("Gabun") < liste.index("Grenada") < liste.index("Griechenland – Athen")
    assert liste.index("Mexiko") < liste.index("Mikronesien") < liste.index("Moldau, Republik")
    assert liste.index("Sri Lanka") < liste.index("St. Kitts und Nevis") < liste.index("St. Lucia") \
        < liste.index("St. Vincent und die Grenadinen") < liste.index("Südafrika – Kapstadt")
    assert "Grenada" not in ohne


def test_eigene_zeile_hat_vorrang_vor_der_zuordnung():
    p = Pauschalen([
        {"jahr": 2026, "land": "Deutschland", "ort": "", "voll": 28, "teil": 14, "nacht": 20, "sortierung": 0},
        {"jahr": 2026, "land": "Trinidad und Tobago", "ort": "", "voll": 66, "teil": 44, "nacht": 203, "sortierung": 1},
        {"jahr": 2026, "land": "Grenada", "ort": "", "voll": 50, "teil": 33, "nacht": 150, "sortierung": 2},
        {"jahr": 2026, "land": "Luxemburg", "ort": "", "voll": 63, "teil": 42, "nacht": 139, "sortierung": 3},
    ])
    assert p.get(2026, "Grenada").voll == 5000 and p.get(2026, "Grenada").land == "Grenada"
    assert p.laender(2026).count("Grenada") == 1
    # Ohne Zielland in der Tabelle kommt das Land nicht in die Auswahl
    assert "Mikronesien" not in p.laender(2026)
