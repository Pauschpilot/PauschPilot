"""Ortsverzeichnis: Land passend zum Reiseziel vorschlagen (rk/orte.py, /api/ort, Reiseformular)."""
import gzip

import pytest

from rk import orte
from rk.dienste import lade_pauschalen
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen, reise

PARIS = "Frankreich – Paris sowie Departements 77, 78, 91 bis 95"


@pytest.fixture()
def auswahl(app):
    """Länderauswahl für eine Reise im Jahr 2026 (mit eigenen Sätzen für Paris, London, Athen …)."""
    with app.app_context():
        return orte.aufbau(lade_pauschalen(), 2026)


@pytest.fixture()
def auswahl_2027(app):
    """Länderauswahl ab 2027: umbenannte Länder, kein eigener Satz mehr für Paris, London, Athen, Riad und Djidda."""
    with app.app_context():
        return orte.aufbau(lade_pauschalen(), 2027)


def test_vereinfachen():
    assert orte.vereinfachen("Zürich") == "zurich"
    assert orte.vereinfachen("København") == "kobenhavn"
    assert orte.vereinfachen("Frankfurt (Oder)") == "frankfurt oder"
    assert orte.vereinfachen("  Neustadt an der Weinstraße ") == "neustadt an der weinstrasse"
    assert orte.vereinfachen("") == ""


def test_datei_nennt_quelle_und_lizenz():
    text = gzip.decompress(orte.DATEI.read_bytes()).decode("utf-8")
    kopf = text.split("\n", 1)[0]
    assert "GeoNames" in kopf and "CC BY 4.0" in kopf
    assert len(orte._laden()) > 200_000


@pytest.mark.parametrize("ort, land, status, vorschlag", [
    ("Wien", "Deutschland", "eindeutig", "Österreich"),
    ("Wien", "Österreich", "passt", "Österreich"),
    ("Wien, Kunde Muster GmbH", "Deutschland", "eindeutig", "Österreich"),
    ("Pressburg", "Deutschland", "eindeutig", "Slowakische Republik"),
    ("København", "Deutschland", "eindeutig", "Dänemark"),
    ("St. Pölten", "Deutschland", "eindeutig", "Österreich"),
    ("Peking", "Deutschland", "eindeutig", "China – Peking"),  # winziger Namensvetter in Deutschland zählt nicht
    ("Hamburg", "Deutschland", "passt", "Deutschland"),
    ("Hamburg Hafen", "Österreich", "eindeutig", "Deutschland"),
    ("Messe München", "Österreich", "eindeutig", "Deutschland"),
    ("Airport Hamburg", "Österreich", "eindeutig", "Deutschland"),
    ("Halle", "Deutschland", "passt", "Deutschland"),  # gibt es auch in Belgien
    ("Linz", "Deutschland", "passt", "Deutschland"),  # Linz am Rhein
    ("Frankfurt (Oder)", "Polen – im Übrigen", "eindeutig", "Deutschland"),
    # Städte mit eigenem Satz
    ("Mailand", "Deutschland", "eindeutig", "Italien – Mailand"),
    ("Milano", "Italien – im Übrigen", "eindeutig", "Italien – Mailand"),
    ("Rom", "Italien – Mailand", "eindeutig", "Italien – Rom"),
    ("Fiumicino", "Italien – Rom", "passt", "Italien – Rom"),  # anderer Ort, gewählte Stadt bleibt
    ("Lyon", "Deutschland", "eindeutig", "Frankreich – im Übrigen"),
    ("Versailles", "Deutschland", "eindeutig", PARIS),
    ("Paris", "Frankreich – im Übrigen", "eindeutig", PARIS),
    ("Paris", "USA – im Übrigen", "passt", "USA – im Übrigen"),  # Paris (Texas)
    ("Las Palmas", "Deutschland", "eindeutig", "Spanien – Kanarische Inseln"),
    ("Kowloon", "Deutschland", "eindeutig", "China – Hongkong"),
    ("Brooklyn", "Deutschland", "eindeutig", "USA – New York City"),
    ("Brooklyn", "USA – New York City", "passt", "USA – New York City"),
    ("Washington, D. C.", "Deutschland", "eindeutig", "USA – Washington, D. C."),
    # unbekannt: nichts tun
    ("Unterlüß", "Deutschland", "unbekannt", None),
    ("Mitte", "Deutschland", "unbekannt", None),
    ("", "Deutschland", "unbekannt", None),
])
def test_pruefen(auswahl, ort, land, status, vorschlag):
    e = orte.pruefen(ort, land, auswahl)
    assert (e["status"], e["land"]) == (status, vorschlag)
    if vorschlag:
        assert vorschlag in auswahl


def test_mehrdeutig_fragt_nach(auswahl):
    e = orte.pruefen("Valencia", "Deutschland", auswahl)
    assert e["status"] == "mehrdeutig" and e["land"] is None
    assert {"Spanien – im Übrigen", "Venezuela"} <= set(e["auswahl"]) and len(e["auswahl"]) <= 4
    assert orte.pruefen("Valencia", "Venezuela", auswahl)["status"] == "passt"
    e = orte.pruefen("Hamilton", "Deutschland", auswahl)
    assert e["status"] == "mehrdeutig" and "Neuseeland" in e["auswahl"]


def test_luxemburg_und_mutterland(auswahl):
    e = orte.pruefen("Kabul", "Deutschland", auswahl)
    assert e["land"] == "Luxemburg" and "Afghanistan" in e["zusatz"] and "Luxemburg" in e["zusatz"]
    assert orte.pruefen("Kabul", "Luxemburg", auswahl)["status"] == "passt"
    e = orte.pruefen("Papeete", "Deutschland", auswahl)
    assert e["land"] == "Frankreich – im Übrigen" and "Mutterland" in e["zusatz"]


def test_letzte_reise_dorthin(auswahl):
    # klärt einen mehrdeutigen Ort
    e = orte.pruefen("Valencia", "Deutschland", auswahl, frueher="Spanien – im Übrigen")
    assert (e["status"], e["land"]) == ("eindeutig", "Spanien – im Übrigen") and "letzten Reise" in e["zusatz"]
    # setzt einen früheren Tippfehler nicht fort
    assert orte.pruefen("Wien", "Deutschland", auswahl, frueher="Deutschland")["land"] == "Österreich"
    # unbekannter Ort: hilft nur, solange noch „Deutschland“ steht
    assert orte.pruefen("Unterlüß", "Deutschland", auswahl, frueher="Österreich")["land"] == "Österreich"
    assert orte.pruefen("Unterlüß", "Österreich", auswahl, frueher="Deutschland")["status"] == "unbekannt"


def test_frueherer_eintrag_aus_anderem_jahr(app, auswahl):
    with app.app_context():
        p = lade_pauschalen()
    assert orte.in_auswahl("Österreich", p, auswahl) == "Österreich"
    assert orte.in_auswahl("Gibt es nicht", p, auswahl) is None
    assert orte.in_auswahl(None, p, auswahl) is None


def test_alle_staedte_der_tabelle_werden_erkannt(auswahl):
    """Jede Stadt mit eigenem Satz findet ihren Eintrag – bei Namensvettern im Ausland steht er zur Wahl."""
    suchtext = {"Paris sowie Departements 77, 78, 91 bis 95": "Paris", "Kanarische Inseln": "Santa Cruz de Tenerife"}
    for schluessel, (land, ort) in auswahl.items():
        if ort and ort != orte.UEBRIGEN:
            e = orte.pruefen(suchtext.get(ort, ort), "Deutschland", auswahl)
            assert e["land"] == schluessel or schluessel in e["auswahl"], (schluessel, e)


@pytest.mark.parametrize("ort, vorschlag", [
    ("Pressburg", "Slowakei"), ("Prag", "Tschechien"), ("Minsk", "Belarus"),
    ("Paris", "Frankreich"), ("Versailles", "Frankreich"), ("Lyon", "Frankreich"), ("London", "Vereinigtes Königreich"),
    ("Athen", "Griechenland"), ("Riad", "Saudi-Arabien"), ("Dschidda", "Saudi-Arabien"),
    ("New York", "USA – New York City"), ("Mailand", "Italien – Mailand"), ("Wien", "Österreich"),
])
def test_pruefen_ab_2027(auswahl_2027, ort, vorschlag):
    e = orte.pruefen(ort, "Deutschland", auswahl_2027)
    assert (e["status"], e["land"]) == ("eindeutig", vorschlag)
    assert orte.pruefen(ort, vorschlag, auswahl_2027)["status"] == "passt"


def test_umbenannte_laender_in_der_auswahl_des_jahres(app, auswahl, auswahl_2027):
    """Das BMF nennt Länder nicht jedes Jahr gleich: Der Vorschlag kommt mit dem Namen aus der Tabelle des Reisejahres."""
    assert orte.pruefen("Prag", "Deutschland", auswahl)["land"] == "Tschechische Republik"
    assert orte.pruefen("Minsk", "Deutschland", auswahl)["land"] == "Weißrussland"
    assert orte.pruefen("London", "Deutschland", auswahl)["land"] == "Vereinigtes Königreich – London"
    with app.app_context():
        p = lade_pauschalen()
    # Land der letzten Reise dorthin als Eintrag der Auswahl – auch aus der Tabelle eines anderen Jahres
    assert orte.in_auswahl("Tschechische Republik", p, auswahl_2027) == "Tschechien"
    assert orte.in_auswahl("Tschechien", p, auswahl) == "Tschechische Republik"
    assert orte.in_auswahl(PARIS, p, auswahl_2027) == "Frankreich"
    assert orte.in_auswahl("Frankreich – im Übrigen", p, auswahl_2027) == "Frankreich"
    assert orte.in_auswahl("Frankreich", p, auswahl) == "Frankreich – im Übrigen"
    assert orte.in_auswahl("Vereinigtes Königreich – London", p, auswahl_2027) == "Vereinigtes Königreich"


def test_abfrage_nimmt_die_auswahl_des_reisejahres(app):
    admin = admin_einrichten(app)
    assert admin.get("/api/ort?ort=Paris&land=Deutschland&jahr=2026").get_json()["land"] == PARIS
    assert admin.get("/api/ort?ort=Paris&land=Deutschland&jahr=2027").get_json()["land"] == "Frankreich"
    assert admin.get("/api/ort?ort=Prag&land=Deutschland&jahr=2026").get_json()["land"] == "Tschechische Republik"
    assert admin.get("/api/ort?ort=Prag&land=Deutschland&jahr=2027").get_json()["land"] == "Tschechien"
    # gespeicherter Eintrag aus der Tabelle eines anderen Jahres: dasselbe Land, keine Rückfrage
    for ort, land, jahr in (("Brno", "Tschechische Republik", 2027), ("Prag", "Tschechien", 2026),
                            ("Paris", PARIS, 2027), ("Lyon", "Frankreich – im Übrigen", 2027),
                            ("Lyon", "Frankreich", 2026), ("London", "Vereinigtes Königreich – London", 2027)):
        j = admin.get("/api/ort", query_string={"ort": ort, "land": land, "jahr": jahr}).get_json()
        assert j["status"] == "passt", (ort, land, jahr, j)
    # aber: 2026 hat Paris einen eigenen Satz – mit „Frankreich“ (Eintrag 2027) kommt der Vorschlag
    j = admin.get("/api/ort", query_string={"ort": "Paris", "land": "Frankreich", "jahr": 2026}).get_json()
    assert (j["status"], j["land"]) == ("eindeutig", PARIS)
    # ohne (gültiges) Jahr: die neueste Tabelle
    for jahr in ("", "&jahr=", "&jahr=abcd", "&jahr=99999"):
        assert admin.get(f"/api/ort?ort=Prag&land=Deutschland{jahr}").get_json()["land"] == "Tschechien"


def test_laendernamen_passen_zur_tabelle(auswahl, auswahl_2027):
    # LAENDER nennt die Namen der neuesten Tabelle; in der Auswahl eines früheren Jahres findet sich jedes Land
    # unter seinem damaligen Namen
    laender = {land for land, _ort in auswahl_2027.values()}
    assert set(orte.LAENDER.values()) <= laender
    assert laender <= set(orte.LAENDER.values())
    frueher = orte._Laender(auswahl)
    assert all(frueher.name(land) for land in orte.LAENDER.values())
    assert {land for land, _ort in auswahl.values()} == {frueher.name(land) for land in orte.LAENDER.values()}
    assert not set(orte.OHNE_SATZ.values()) & laender
    assert set(orte.GEBIETE.values()) <= set(orte.LAENDER)
    assert not set(orte.LAENDER) & set(orte.OHNE_SATZ) and not set(orte.LAENDER) & set(orte.GEBIETE)


def test_ohne_datei_kein_vorschlag(monkeypatch, auswahl, tmp_path):
    monkeypatch.setattr(orte, "DATEI", tmp_path / "fehlt.csv.gz")
    monkeypatch.setattr(orte, "_tabelle", None)
    assert orte.pruefen("Wien", "Deutschland", auswahl)["status"] == "unbekannt"


def test_abfrage_nur_angemeldet(app):
    r = app.test_client().get("/api/ort?ort=Wien&land=Deutschland")
    assert r.status_code == 302
    admin = admin_einrichten(app)
    j = admin.get("/api/ort?ort=Wien&land=Deutschland").get_json()
    assert (j["status"], j["land"], j["ort"]) == ("eindeutig", "Österreich", "Wien")


def test_abfrage_mit_letzter_reise(app):
    admin = admin_einrichten(app)
    assert admin.get("/api/ort?ort=Valencia&land=Deutschland").get_json()["status"] == "mehrdeutig"
    reise(admin, ziel="Valencia", land="Spanien – im Übrigen")
    j = admin.get("/api/ort?ort=valencia&land=Deutschland").get_json()
    assert (j["status"], j["land"]) == ("eindeutig", "Spanien – im Übrigen")
    # die gerade bearbeitete Reise zählt nicht mit
    rid = db(app).execute("SELECT id FROM reisen WHERE ziel = 'Valencia'").fetchone()[0]
    assert admin.get(f"/api/ort?ort=Valencia&land=Deutschland&id={rid}").get_json()["status"] == "mehrdeutig"
    # stornierte Reisen auch nicht
    con = db(app)
    con.execute("UPDATE reisen SET status = 'storniert'")
    con.commit()
    assert admin.get("/api/ort?ort=Valencia&land=Deutschland").get_json()["status"] == "mehrdeutig"


def test_nutzer_sieht_nur_eigene_reisen(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    reise(admin, ziel="Valencia", land="Venezuela")
    assert admin.get("/api/ort?ort=Valencia&land=Deutschland").get_json()["land"] == "Venezuela"
    erika = als(app, "erika")
    assert erika.get("/api/ort?ort=Valencia&land=Deutschland").get_json()["status"] == "mehrdeutig"


def test_formular_hat_hinweis_und_rueckfrage(app):
    admin = admin_einrichten(app)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert 'id="land-hinweis"' in seite and 'id="land-fenster"' in seite and '"ortApi"' in seite
