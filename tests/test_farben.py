"""Firmenfarben: Kontrastregeln, Vorlagen, Speichern und Vorschau."""
from rk import farben
from test_app import admin_einrichten, als, mitarbeiter_anlegen


def test_vorlagen_erfuellen_kontrastregeln():
    for v in farben.VORLAGEN:
        _, fehler = farben.pruefen(v)
        assert fehler == {}, v["name"]
    assert farben.VORLAGEN[0]["farbe_kopf"] == farben.STANDARD["farbe_kopf"]


def test_zu_helle_farben_mit_vorschlag():
    w, fehler = farben.pruefen({"farbe_kopf": "#4A90E2", "farbe_akzent": "#888888", "farbe_zweit": "#9ECAFF"})
    assert set(fehler) == {"farbe_kopf", "farbe_akzent", "farbe_zweit"}
    assert farben.kontrast(fehler["farbe_kopf"]["vorschlag"], "#FFFFFF") >= farben.MIN_KOPF
    assert farben.kontrast(fehler["farbe_zweit"]["vorschlag"], farben.PAPIER) >= farben.MIN_SCHRIFT
    vorschlaege = {f: fehler[f]["vorschlag"] for f in fehler}
    assert farben.pruefen(vorschlaege)[1] == {}


def test_css_nur_bei_eigenen_farben_und_nur_hexwerte():
    assert farben.css({}) == ""
    assert farben.css(farben.STANDARD) == ""
    eigen = farben.css({"farbe_kopf": "#14392A", "farbe_akzent": "#E8C547", "farbe_zweit": "#2C7A4B"})
    assert "--kopf:#14392A;" in eigen and "--auf-gelb:" in eigen
    # Manipulierte Werte (z. B. aus einer fremden Sicherung) landen nie im CSS
    boese = farben.css({"farbe_kopf": "#000;}body{display:none", "farbe_akzent": "red", "farbe_zweit": "#1F5FAF"})
    assert boese == ""
    assert farben.normalisieren("abc") == "#AABBCC"


def test_schrift_auf_akzent_automatisch():
    assert farben.schrift_auf("#FFBE00", "#0B2146") == "#0B2146"
    assert farben.schrift_auf("#7A1F3D", "#0B2146") == "#FFFFFF"


def test_speichern_vorschau_und_rechte(app):
    admin = admin_einrichten(app)
    seite = admin.get("/einstellungen").get_data(as_text=True)
    assert 'id="farben"' in seite and "Waldgrün" in seite
    assert 'id="firmenfarben"' not in admin.get("/").get_data(as_text=True)
    # Vorschau rechnet, speichert aber nichts
    j = admin.post("/einstellungen/farben", data={"farbe_kopf": "#9ECAFF", "farbe_akzent": "#E8C547",
                                                  "farbe_zweit": "#2C7A4B"}).get_json()
    assert "farbe_kopf" in j["fehler"] and j["variablen"]["--gelb"] == "#E8C547"
    # Gültige Farben speichern -> überall aktiv, auch auf der Anmeldeseite
    formular = {"firma": "Muster GmbH", "abrechnungsart": "unternehmer", "skr": "03", "logo_kopf": "keins",
                "logo_pdf": "keins", "km_satz": "0,30", "farbe_kopf": "#14392A", "farbe_akzent": "#E8C547",
                "farbe_zweit": "#2C7A4B"}
    admin.post("/einstellungen", data=formular)
    assert "--kopf:#14392A;" in admin.get("/").get_data(as_text=True)
    anmeldeseite = app.test_client().get("/anmelden").get_data(as_text=True)
    assert "--kopf:#14392A;" in anmeldeseite and 'content="#14392A"' in anmeldeseite
    # Zu helle Kopfzeile wird abgelehnt, die bisherigen Farben bleiben
    r = admin.post("/einstellungen", data=dict(formular, farbe_kopf="#DDEEFF"), follow_redirects=True)
    text = r.get_data(as_text=True)
    assert "zu hell" in text and "--kopf:#14392A;" in text
    # Nutzer dürfen weder speichern noch die Vorschau abrufen
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    assert erika.post("/einstellungen/farben", data={}).status_code == 403
    assert erika.post("/einstellungen", data=formular).status_code == 403
    assert "--kopf:#14392A;" in erika.get("/").get_data(as_text=True)


def test_pdf_ueberschrift():
    assert farben.pdf_ueberschrift({}) == "#174C8C"
    eigene = farben.pdf_ueberschrift({"farbe_kopf": "#14392A", "farbe_akzent": "#E8C547", "farbe_zweit": "#2C7A4B"})
    assert farben.kontrast(eigene, "#FFFFFF") >= 4.5
