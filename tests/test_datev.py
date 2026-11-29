"""DATEV-Buchungsstapel (Review B6 und kleinere Hinweise).

- Eine Abrechnung über zwei Wirtschaftsjahre wird nicht erstellt (der Stapel wäre ungültig).
- Wirtschaftsjahr ≠ Kalenderjahr: Dezember bis Januar im selben Wirtschaftsjahr geht.
- Negative Beträge, Zeichen außerhalb von cp1252, nur Ziffern 0–9, Übernachtungskonto, keine Ersatznummern
  für Berater und Mandant.
"""
from datetime import date

from rk import datev
from test_app import admin_einrichten, db, reise


def einstellung(app, schluessel, wert):
    con = db(app)
    con.execute("UPDATE einstellungen SET wert = ? WHERE schluessel = ?", (wert, schluessel))
    con.commit()


def abrechnungen(app):
    return [tuple(z) for z in db(app).execute("SELECT id, nr FROM abrechnungen")]


def kopf_und_zeilen(admin, aid):
    text = admin.get(f"/abrechnung/{aid}/csv").get_data().decode("cp1252")
    zeilen = text.strip().split("\r\n")
    return zeilen[0].split(";"), zeilen[2:]


def posten(**anders):
    p = {"art": "vma", "betrag": 2050, "konto": "4674", "gegenkonto": "1890", "datum": date(2026, 3, 10),
         "beleg": "RKA-2026-001", "text": "VMA Hamburg 10.03.26"}
    p.update(anders)
    return p


E = {"datev_berater": "1001", "datev_mandant": "1", "wj_beginn_monat": "1", "sachkontenlaenge": "4",
     "konto_vma": "4674", "konto_fahrt": "4673", "konto_uebernachtung": "4676", "gegenkonto": "1890"}


# ---------------------------------------------------------------- B6: zwei Wirtschaftsjahre

def test_abrechnung_ueber_zwei_wirtschaftsjahre_wird_nicht_erstellt(app):
    admin = admin_einrichten(app)
    reise(admin, tag="2026-12-15")
    reise(admin, tag="2027-01-12")
    s = admin.get("/abrechnung?von=2026-12-01&bis=2027-01-31").get_data(as_text=True)
    assert "So lässt sich keine Abrechnung erstellen" in s and "zwei Wirtschaftsjahren" in s
    assert 'type="submit" disabled>Abrechnung erstellen' in s
    s = admin.post("/abrechnung/erstellen", data={"von": "2026-12-01", "bis": "2027-01-31"},
                   follow_redirects=True).get_data(as_text=True)
    assert "Die Abrechnung wurde nicht erstellt." in s
    assert abrechnungen(app) == []


def test_wirtschaftsjahr_ab_juli_dezember_bis_januar_geht(app):
    admin = admin_einrichten(app)
    einstellung(app, "wj_beginn_monat", "7")
    reise(admin, tag="2026-12-15")
    reise(admin, tag="2027-01-12")
    admin.post("/abrechnung/erstellen", data={"von": "2026-12-01", "bis": "2027-01-31"})
    (aid, nr), = abrechnungen(app)
    kopf, zeilen = kopf_und_zeilen(admin, aid)
    assert kopf[12:16] == ["20260701", "4", "20261201", "20270131"]
    assert len(zeilen) == 2
    # Juni und Juli liegen in zwei Wirtschaftsjahren
    reise(admin, tag="2026-06-15")
    reise(admin, tag="2026-07-15")
    admin.post("/abrechnung/erstellen", data={"von": "2026-06-01", "bis": "2026-07-31"})
    assert len(abrechnungen(app)) == 1


def test_sperrgruende():
    assert datev.sperrgruende(E, date(2026, 3, 1), date(2026, 3, 31)) == []
    assert datev.sperrgruende(E, date(2026, 3, 31), date(2026, 3, 1)) == ["Der Zeitraum endet vor seinem Beginn."]
    assert "zwei Wirtschaftsjahren" in datev.sperrgruende(E, date(2026, 12, 1), date(2027, 1, 31))[0]


# ---------------------------------------------------------------- Prüfung der Einstellungen

def test_nur_ziffern_null_bis_neun():
    assert datev._nur_ziffern("1001²", "") == "1001"
    assert datev._nur_ziffern("٤٦٧٤", "") == ""          # arabische Ziffern zählen nicht
    probleme = datev.pruefe(dict(E, konto_vma="467４"), date(2026, 3, 1), date(2026, 3, 31))
    assert "Konto Verpflegung („467４“) hat nicht 4 Stellen." in probleme


def test_uebernachtungskonto_wird_geprueft_wenn_gebucht():
    falsch = dict(E, konto_uebernachtung="12")
    zeitraum = (date(2026, 3, 1), date(2026, 3, 31))
    assert datev.pruefe(falsch, *zeitraum, posten=[posten()]) == []
    assert datev.pruefe(falsch, *zeitraum, posten=[posten(), posten(art="uebernachtung", konto="12")]) == \
        ["Konto Übernachtung („12“) hat nicht 4 Stellen."]


def test_ohne_berater_und_mandant_keine_ersatznummern():
    ohne = dict(E, datev_berater="", datev_mandant="")
    zeitraum = (date(2026, 3, 1), date(2026, 3, 31))
    assert len(datev.pruefe(ohne, *zeitraum)) == 2
    kopf = datev.erzeuge([posten()], ohne, *zeitraum, "Test").decode("cp1252").split("\r\n")[0].split(";")
    assert kopf[10:12] == ["", ""]
    kopf = datev.erzeuge([posten()], E, *zeitraum, "Test").decode("cp1252").split("\r\n")[0].split(";")
    assert kopf[10:12] == ["1001", "1"]


# ---------------------------------------------------------------- Beträge und Zeichen

def test_betrag_mit_vorzeichen():
    assert datev._betrag(2050) == "20,50"
    assert datev._betrag(-2050) == "-20,50"
    assert datev._betrag(-5) == "-0,05"


def test_negativer_betrag_wird_haben_buchung():
    zeilen = datev.erzeuge([posten(), posten(betrag=-2050)], E, date(2026, 3, 1), date(2026, 3, 31),
                           "Test").decode("cp1252").strip().split("\r\n")[2:]
    assert [z.split(";")[:2] for z in zeilen] == [["20,50", '"S"'], ["20,50", '"H"']]


def test_zeichen_ausserhalb_cp1252_werden_umgeschrieben():
    assert datev.cp1252_text("Łódź") == "Lódz"
    assert datev.cp1252_text("Târgu Mureș, Đakovo, İstanbul") == "Târgu Mures, Dakovo, Istanbul"
    assert datev.cp1252_text("Straße – „Zürich“") == "Straße – „Zürich“"   # cp1252 kennt das alles
    text = datev.erzeuge([posten(text="VMA Łódź 10.03.26")], E, date(2026, 3, 1), date(2026, 3, 31),
                         "Test").decode("cp1252")
    assert '"VMA Lódz 10.03.26"' in text and "?" not in text
