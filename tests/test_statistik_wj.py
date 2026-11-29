"""Statistik nach Wirtschaftsjahr (Review E: Statistik nach Kalenderjahr statt Wirtschaftsjahr).

- Beginnt das Wirtschaftsjahr im Januar, bleibt alles beim Kalenderjahr.
- Sonst zählt die Statistik je Wirtschaftsjahr, benannt nach dem Jahr, in dem es beginnt („2026/27“ = Juli 2026 bis
  Juni 2027). Reisen zählen im Monat ihrer Rückkehr, Bewirtungen am Tag der Bewirtung. Die Monate stehen in der
  Reihenfolge des Wirtschaftsjahres.
"""
from rk import statistik
from test_app import admin_einrichten, db, reise
from test_bewirtung import anlegen


def wj_ab(app, monat: int):
    con = db(app)
    con.execute("UPDATE einstellungen SET wert = ? WHERE schluessel = 'wj_beginn_monat'", (str(monat),))
    con.commit()


def test_namen_und_zuordnung():
    assert statistik.wj_jahr("2026-06-30", 7) == 2025 and statistik.wj_jahr("2026-07-01", 7) == 2026
    assert statistik.wj_jahr("2026-01-01", 1) == 2026
    assert statistik.zeitraum_name(2026, 1) == "2026" and statistik.zeitraum_name(2026, 7) == "2026/27"
    assert statistik.zeitraum_name(2099, 10) == "2099/00"
    assert statistik.zeitraum_text(2026, 1) is None
    assert statistik.zeitraum_text(2026, 7) == "Juli 2026 bis Juni 2027"
    assert statistik.zeitraum_text(2026, 2) == "Februar 2026 bis Januar 2027"
    monate = statistik._monate(2026, 7, gesamt=0)
    assert [m["kurz"] for m in monate][:2] == ["Jul", "Aug"] and monate[-1]["titel"] == "Juni 2027"
    assert monate[0]["name"] == "Juli 2026"
    assert [m["name"] for m in statistik._monate(2026, 1)][:2] == ["Januar", "Februar"]


def test_kalenderjahr_bleibt_wie_bisher(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-06-15", ziel="Bonn")
    reise(admin, tag="2026-07-10", ziel="Kiel")
    s = admin.get("/statistik?jahr=2026").get_data(as_text=True)
    assert "Statistik 2026" in s and "Wirtschaftsjahr" not in s
    assert "Bonn" in s and "Kiel" in s


def test_abweichendes_wirtschaftsjahr(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-06-15", ziel="Bonn")      # WJ 2025/26
    reise(admin, tag="2026-07-10", ziel="Kiel")      # WJ 2026/27
    reise(admin, tag="2027-06-20", ziel="Ulm")       # WJ 2026/27
    anlegen(admin, tag="2026-08-05", lokal="Gasthaus Juli")
    wj_ab(app, 7)
    s = admin.get("/statistik").get_data(as_text=True)    # neuestes Wirtschaftsjahr zuerst
    assert "Statistik 2026/27" in s and "Wirtschaftsjahr Juli 2026 bis Juni 2027" in s
    assert "Kiel" in s and "Ulm" in s and "Bonn" not in s and "Gasthaus Juli" in s
    assert '<option value="2025" >2025/26</option>' in s.replace("selected", "")
    assert s.index(">Jul<") < s.index(">Jan<") < s.index(">Jun<")   # Monate in der Reihenfolge des WJ
    assert 'data-titel="Juli 2026"' in s and 'data-titel="Juni 2027"' in s
    alt = admin.get("/statistik?jahr=2025").get_data(as_text=True)
    assert "Statistik 2025/26" in alt and "Bonn" in alt and "Kiel" not in alt


def test_ungueltiger_monat_gilt_als_januar(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-03-10", ziel="Bonn")
    wj_ab(app, 13)
    s = admin.get("/statistik?jahr=99999")
    assert s.status_code == 200 and "Statistik 2026" in s.get_data(as_text=True)
