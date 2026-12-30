"""Jahreswechsel: Pauschalen importieren und exportieren, Hinweis bei fehlender Jahrestabelle, Zahlengrenzen.
(Importiert wird in das Jahr 2028 – 2026 und 2027 bringt PauschPilot mit, siehe test_pauschalen_2027.py.)

- Import liest nur Semikolon-Dateien und ersetzt ein Jahr nur, wenn die ganze Datei in Ordnung ist.
- Export setzt Felder mit Semikolon in Anführungszeichen und beginnt mit einem BOM (Excel erkennt die Umlaute).
- Fehlt die Tabelle eines Jahres, weist jede Reise darauf hin – auch im Inland.
- Unendliche, zu große, negative oder leere Beträge werden abgelehnt statt still gespeichert.
"""
import io
from datetime import datetime

import pytest

from rk.berechnung import Pauschalen, berechne_reise
from rk.db import pauschalen_betraege, zahl
from rk.formate import zahl_de
from test_app import admin_einrichten, db, reise

KOPF = "Land;Ort;24h;An-/Abreisetag;Übernachtung;Hinweis\n"
dt = datetime.fromisoformat


def importieren(client, text, jahr="2028", kodierung="utf-8"):
    return client.post("/pauschalen/import", data={"jahr": jahr, "datei": (io.BytesIO(text.encode(kodierung)), "p.csv")},
                       content_type="multipart/form-data", follow_redirects=True)


def zeilen(app, jahr):
    return [tuple(z) for z in db(app).execute(
        "SELECT land, ort, voll, teil, nacht, hinweis FROM pauschalen WHERE jahr = ? "
        "ORDER BY land != 'Deutschland', sortierung, land, ort", (jahr,))]


def test_import_mit_kopfzeile_anfuehrungszeichen_und_bom(app):
    admin = admin_einrichten(app)
    text = KOPF + 'Deutschland;;28;14;20;Inland\nAlbanien;;27;18;112;"Hinweis; mit Semikolon"\nÄgypten;;50;33;112\n'
    s = importieren(admin, text, kodierung="utf-8-sig").get_data(as_text=True)
    assert "3 Zeilen für 2028 importiert" in s
    assert zeilen(app, 2028) == [("Deutschland", "", 28, 14, 20, "Inland"),
                                 ("Albanien", "", 27, 18, 112, "Hinweis; mit Semikolon"),
                                 ("Ägypten", "", 50, 33, 112, "")]


def test_import_ohne_deutschland_ergaenzt_inland(app):
    admin = admin_einrichten(app)
    importieren(admin, "Albanien;;27;18;112;\n")
    assert zeilen(app, 2028)[0][:5] == ("Deutschland", "", 28, 14, 20)


@pytest.mark.parametrize("text, meldung", [
    ("Land,Ort,24h,An-/Abreisetag,Übernachtung,Hinweis\nAlbanien,,27,18,112,\n", "nicht mit Semikolon getrennt"),
    ("Land;Ort;24 Stunden;Teil;Nacht;Hinweis\nAlbanien;;27;18;112;\n", "Die Kopfzeile muss"),
    (KOPF + "Albanien;;27;18\n", "Zeile 2: Es sind nur 4 Spalten"),
    (KOPF + "Albanien;;27;18;112;Hinweis; mit Semikolon\n", "Zeile 2: Zu viele Spalten"),
    (KOPF + ";;27;18;112;\n", "Zeile 2: Das Land fehlt"),
    (KOPF + "Albanien;;27;18;112;\nalbanien;;27;18;112;\n", "Zeile 3: „albanien“ steht doppelt"),
    (KOPF + "Albanien;;inf;18;112;\n", "keine gültige Zahl"),
    (KOPF + "Albanien;;1e30;18;112;\n", "zwischen 0 und 1000 €"),
    (KOPF + "Albanien;;27;-18;112;\n", "zwischen 0 und 1000 €"),
    (KOPF + "Albanien;;27;18;;\n", "Betrag „Übernachtung“ fehlt"),
    (KOPF + "Albanien;;0;0;112;\n", "größer als 0 €"),
    (KOPF + "Albanien;;18;27;112;\n", "höher als der Satz für 24 Stunden"),
    (KOPF, "keine Zeilen gefunden"),
])
def test_fehlerhafter_import_aendert_nichts(app, text, meldung):
    admin = admin_einrichten(app)
    vorher = zeilen(app, 2026)
    s = importieren(admin, text, jahr="2026").get_data(as_text=True)
    assert "Import fehlgeschlagen, es wurde nichts geändert." in s
    assert meldung in s
    assert zeilen(app, 2026) == vorher


def test_import_nennt_hoechstens_drei_fehler(app):
    admin = admin_einrichten(app)
    text = KOPF + "".join(f"Land {i};;x;18;112;\n" for i in range(6))
    s = importieren(admin, text).get_data(as_text=True)
    assert "Zeile 4" in s and "Zeile 5" not in s and "und 3 weitere" in s
    assert zeilen(app, 2028) == []


def test_import_nur_fuer_gueltige_jahre(app):
    admin = admin_einrichten(app)
    s = importieren(admin, "Albanien;;27;18;112;\n", jahr="99999").get_data(as_text=True)
    assert "Bitte ein gültiges Jahr angeben." in s
    assert zeilen(app, 99999) == []


def test_export_mit_bom_und_anfuehrungszeichen_laesst_sich_wieder_importieren(app):
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("UPDATE pauschalen SET hinweis = 'a; b \"c\"' WHERE jahr = 2026 AND land = 'Albanien'")
    con.commit()
    antwort = admin.get("/pauschalen/export?jahr=2026")
    roh = antwort.get_data()
    assert roh.startswith(b"\xef\xbb\xbf") and "charset=utf-8" in antwort.headers["Content-Type"]
    text = roh.decode("utf-8-sig")
    assert text.startswith(KOPF.strip() + "\r\n")
    assert 'Albanien;;' in text and ';"a; b ""c"""\r\n' in text
    s = importieren(admin, text, kodierung="utf-8-sig").get_data(as_text=True)
    assert "importiert" in s
    assert zeilen(app, 2028) == zeilen(app, 2026)
    assert len(zeilen(app, 2026)) > 200


def test_pauschalen_formular_leerer_betrag_wird_nicht_zu_null(app):
    admin = admin_einrichten(app)
    con = db(app)
    z = [dict(x) for x in con.execute("SELECT * FROM pauschalen WHERE jahr = 2026 "
                                      "ORDER BY land != 'Deutschland', sortierung, land, ort")]
    f = {"jahr": "2026", "land": [x["land"] for x in z], "ort": [x["ort"] for x in z],
         "voll": [f"{x['voll']:g}" for x in z], "teil": [f"{x['teil']:g}" for x in z],
         "nacht": [f"{x['nacht']:g}" for x in z], "hinweis": [x["hinweis"] for x in z]}
    f["nacht"][1] = ""
    s = admin.post("/pauschalen", data=f, follow_redirects=True).get_data(as_text=True)
    assert f"Zeile „{z[1]['land']}“: Betrag „Übernachtung“ fehlt." in s
    assert con.execute("SELECT nacht FROM pauschalen WHERE jahr = 2026 AND land = ?", (z[1]["land"],)).fetchone()[0] \
        == z[1]["nacht"]


def test_hinweis_bei_fehlender_jahrestabelle_auch_im_inland():
    p = Pauschalen([{"jahr": 2026, "land": "Deutschland", "ort": "", "voll": 28, "teil": 14, "nacht": 20}])
    e = berechne_reise(dt("2026-03-02T07:00"), dt("2026-03-02T18:00"), "Deutschland", p)
    assert "Pauschalentabelle" not in " ".join(e["warnungen"] + e["tage"][0]["hinweise"])
    e = berechne_reise(dt("2027-01-12T07:00"), dt("2027-01-12T18:00"), "Deutschland", p)
    assert e["summen"]["vma"] == 1400
    texte = " ".join(e["warnungen"] + e["tage"][0]["hinweise"])
    assert "Für 2027 ist noch keine Pauschalentabelle angelegt – Werte aus 2026 verwendet." in texte


@pytest.mark.parametrize("text", ["inf", "-inf", "nan", "1e400"])
def test_zahl_lehnt_unendliche_werte_ab(text):
    with pytest.raises(ValueError):
        zahl(text)


def test_zahl_und_betraege():
    assert zahl("1.234,50 €") == 1234.5 and zahl("") == 0.0
    assert pauschalen_betraege("28", "14", "20") == (28, 14, 20)
    assert pauschalen_betraege("66", "44", "0") == (66, 44, 0)
    assert zahl_de(float("inf")) == "?"


def test_kilometer_mit_grenzen(app):
    admin = admin_einrichten(app)
    for km, meldung in (("-5", "nicht negativ"), ("1e9", "Mehr als 100.000 km je Reise"), ("inf", "keine gültige Zahl")):
        s = reise(admin, km=km).get_data(as_text=True)
        assert meldung in s
    assert db(app).execute("SELECT COUNT(*) FROM reisen").fetchone()[0] == 0
    reise(admin, km="123,5")
    assert db(app).execute("SELECT km FROM reisen").fetchone()[0] == 123.5


def test_kilometersatz_mit_grenzen(app):
    admin = admin_einrichten(app)   # stellt den Kilometersatz auf 0,30 €
    einstellungen = {x[0]: x[1] for x in db(app).execute("SELECT schluessel, wert FROM einstellungen")}
    for satz in ("1e30", "inf", "-0,30", "abc"):
        daten = dict(einstellungen, km_satz=satz)
        s = admin.post("/einstellungen", data=daten, follow_redirects=True).get_data(as_text=True)
        assert "Der Kilometersatz muss eine Zahl zwischen 0 und 5 € sein." in s
        assert db(app).execute("SELECT wert FROM einstellungen WHERE schluessel = 'km_satz'").fetchone()[0] == "0,30"
    assert admin.get("/pauschalen?jahr=2026").status_code == 200
