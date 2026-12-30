"""Dreimonatsfrist (Review B4, § 9 Abs. 4a Satz 6 EStG).

Nach drei Monaten an derselben Tätigkeitsstätte entfällt die Verpflegungspauschale, bis die Tätigkeit dort mindestens
vier Wochen unterbrochen war. Die Frist läuft nur, wenn die Person dort an mindestens drei Tagen pro Woche ist.
PauschPilot prüft je Tag – auch bei einer einzelnen langen Reise und bei Reisen über das Fristende hinweg –, markiert
die betroffenen Tage und nennt den Betrag. Es kürzt nicht selbst. Festgeschriebene Reisen zählen mit und bekommen
den Hinweis ebenfalls; ein gespeicherter Hinweis wird dabei neu bestimmt (Review zu 1.20.0).
"""
from datetime import date, datetime, timedelta

import pytest

from rk.berechnung import berechne_reise
from rk.dienste import FRIST_HINWEIS_TAG, erster_tag_nach_dreimonatsfrist, pruefe_dreimonatsfrist
from test_app import admin_einrichten, reise
from test_berechnung import P

dt = datetime.fromisoformat


def eintrag(nr, beginn, ende, ziel="Hamburg", fest=False):
    return {"id": nr, "nr": f"R-{nr}", "fest": fest, "beginn": beginn,
            "daten": {"ziel": ziel, "beginn": beginn, "ende": ende},
            "ergebnis": berechne_reise(dt(beginn), dt(ende), "Deutschland", P)}


def woechentlich(von, bis, wochentage=3, ziel="Hamburg", fest=False):
    """Jede Woche eine Reise Mittwoch bis Freitag (bzw. Mittwoch bis Donnerstag bei zwei Tagen)."""
    reisen, d, nr = [], date.fromisoformat(von), 1
    while d <= date.fromisoformat(bis):
        ende = d + timedelta(days=wochentage - 1)
        reisen.append(eintrag(nr, f"{d}T07:00", f"{ende}T18:00", ziel, fest))
        d, nr = d + timedelta(days=7), nr + 1
    return reisen


def hinweis(x):
    return next((w for w in x["ergebnis"]["warnungen"] if w.startswith("Dreimonatsfrist")), None)


def markiert(x):
    return [t["datum"] for t in x["ergebnis"]["tage"] if t.get("dreimonatsfrist")]


@pytest.mark.parametrize("beginn, danach", [
    ("2026-01-01", "2026-04-01"), ("2026-01-15", "2026-04-15"), ("2026-01-31", "2026-05-01"),
    ("2026-11-30", "2027-03-01"), ("2027-11-30", "2028-03-01"), ("2026-10-31", "2027-01-31"),
])
def test_erster_tag_nach_drei_monaten(beginn, danach):
    """Review: 31.01. + 3 Monate ergab 30.04. als ersten Tag danach – einen Tag zu früh."""
    assert erster_tag_nach_dreimonatsfrist(date.fromisoformat(beginn)) == date.fromisoformat(danach)


def test_eine_lange_reise():
    """Review: Hamburg 01.01.–03.04.2026 bekam keinen Fristhinweis."""
    x = eintrag(1, "2026-01-01T07:00", "2026-04-03T18:00")
    pruefe_dreimonatsfrist([x])
    assert markiert(x) == ["2026-04-01", "2026-04-02", "2026-04-03"]
    assert ("Seit 01.01.2026 regelmäßig in „Hamburg“" in hinweis(x)
            and "endeten am 31.03.2026; 3 Tage dieser Reise mit zusammen 70,00 € liegen danach" in hinweis(x))


def test_reise_ueber_das_fristende_hinweg():
    """Review: wöchentlich ab 07.01., dann 06.–10.04. – 98 € entfallen auf Tage ab dem 07.04."""
    reisen = woechentlich("2026-01-07", "2026-03-27") + [eintrag(99, "2026-04-06T07:00", "2026-04-10T18:00")]
    pruefe_dreimonatsfrist(reisen)
    letzte = reisen[-1]
    assert markiert(letzte) == ["2026-04-07", "2026-04-08", "2026-04-09", "2026-04-10"]
    assert "4 Tage dieser Reise mit zusammen 98,00 € liegen danach" in hinweis(letzte)
    assert all(hinweis(x) is None for x in reisen[:-1])


def test_festgeschriebene_reisen_zaehlen_mit_und_bekommen_den_hinweis():
    """Review 2: Alte festgeschriebene Reisen nach Ablauf der Frist bekamen keinen Hinweis. Die Beträge bleiben."""
    reisen = woechentlich("2026-01-07", "2026-04-17", fest=True) + [eintrag(99, "2026-04-22T07:00", "2026-04-24T18:00")]
    pruefe_dreimonatsfrist(reisen)
    assert all(hinweis(x) is None and not markiert(x) for x in reisen[:-3])   # bis 01.–03.04.
    assert markiert(reisen[-3]) == ["2026-04-08", "2026-04-09", "2026-04-10"]
    assert markiert(reisen[-2]) == ["2026-04-15", "2026-04-16", "2026-04-17"]
    assert "3 Tage dieser Reise mit zusammen 56,00 € liegen danach" in hinweis(reisen[-3])
    assert markiert(reisen[-1]) == ["2026-04-22", "2026-04-23", "2026-04-24"]
    assert reisen[-3]["ergebnis"]["summen"]["vma"] == 1400 + 2800 + 1400


def test_gespeicherter_hinweis_einer_festgeschriebenen_reise_wird_neu_bestimmt():
    """Ein Hinweis aus einer älteren Version wird ersetzt, ein nicht mehr zutreffender entfällt."""
    x = eintrag(1, "2026-01-01T07:00", "2026-04-03T18:00", fest=True)
    x["ergebnis"]["warnungen"].append("Dreimonatsfrist prüfen: Text aus einer älteren Version.")
    pruefe_dreimonatsfrist([x])
    assert [w for w in x["ergebnis"]["warnungen"] if w.startswith("Dreimonatsfrist")] == [hinweis(x)]
    assert "endeten am 31.03.2026; 3 Tage dieser Reise" in hinweis(x)
    assert markiert(x) == ["2026-04-01", "2026-04-02", "2026-04-03"]
    pruefe_dreimonatsfrist([x])   # noch einmal geprüft: nichts doppelt
    assert sum(FRIST_HINWEIS_TAG in t["hinweise"] for t in x["ergebnis"]["tage"]) == 3
    y = eintrag(2, "2026-01-01T07:00", "2026-01-03T18:00", fest=True)
    y["ergebnis"]["warnungen"].append("Dreimonatsfrist prüfen: gilt nicht mehr.")
    y["ergebnis"]["tage"][0].update(dreimonatsfrist=True, hinweise=[FRIST_HINWEIS_TAG])
    pruefe_dreimonatsfrist([y])
    assert hinweis(y) is None and not markiert(y) and FRIST_HINWEIS_TAG not in y["ergebnis"]["tage"][0]["hinweise"]


def test_vier_wochen_pause_beginnt_neu():
    reisen = woechentlich("2026-01-07", "2026-02-27") + woechentlich("2026-03-30", "2026-05-29")
    pruefe_dreimonatsfrist(reisen)
    assert all(hinweis(x) is None for x in reisen)


def test_kuerzere_pause_unterbricht_nicht():
    reisen = woechentlich("2026-01-07", "2026-02-27") + woechentlich("2026-03-18", "2026-04-24")
    pruefe_dreimonatsfrist(reisen)
    assert hinweis(reisen[-1]) is not None


def test_nur_zwei_tage_pro_woche_keine_frist():
    reisen = woechentlich("2026-01-07", "2026-06-30", wochentage=2)
    pruefe_dreimonatsfrist(reisen)
    assert all(hinweis(x) is None for x in reisen)


def test_anderer_ort_zaehlt_nicht_mit():
    reisen = woechentlich("2026-01-07", "2026-03-27") + [eintrag(99, "2026-04-06T07:00", "2026-04-10T18:00", "Kiel")]
    pruefe_dreimonatsfrist(reisen)
    assert hinweis(reisen[-1]) is None


def test_gleicher_ort_unabhaengig_von_schreibweise():
    reisen = woechentlich("2026-01-07", "2026-03-27") + [eintrag(99, "2026-04-06T07:00", "2026-04-10T18:00",
                                                                 "hamburg,")]
    pruefe_dreimonatsfrist(reisen)
    assert hinweis(reisen[-1]) is not None


def test_hinweis_in_der_app(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-01-01", ende_tag="2026-04-03")
    s = admin.get("/?jahr=2026").get_data(as_text=True)
    assert "Dreimonatsfrist prüfen: Seit 01.01.2026 regelmäßig in „Hamburg“" in s
    daten = {"beginn_datum": "2026-01-01", "beginn_zeit": "06:00", "ende_datum": "2026-04-03", "ende_zeit": "20:00",
             "land": "Deutschland", "ziel": "Hamburg", "tage_json": "{}", "id": "1"}
    j = admin.post("/api/berechnen", data=daten).get_json()
    assert any(w.startswith("Dreimonatsfrist prüfen") for w in j["warnungen"])
    assert [t["datum_kurz"] for t in j["tage"] if any("Dreimonatsfrist" in h for h in t["hinweise"])] == \
        ["Mi 01.04.", "Do 02.04.", "Fr 03.04."]
