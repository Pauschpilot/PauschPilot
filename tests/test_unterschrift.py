"""Digitale Unterschrift im Profil sowie Ort, Datum und Unterschriften auf der PDF-Abrechnung."""
import io
import json
from datetime import date, timedelta

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader

from rk import unterschrift
from test_app import admin_einrichten, als, db, einreichen_und_freigeben, mitarbeiter_anlegen, reise


def foto(breite=1200, hoehe=800, mit_strich=True, art="JPEG", papier=(236, 233, 226)) -> bytes:
    """Unterschrift auf leicht grauem Papier, wie vom Handy fotografiert."""
    bild = Image.new("RGB", (breite, hoehe), papier)
    if mit_strich:
        zeichnen = ImageDraw.Draw(bild)
        zeichnen.line([(300, 450), (420, 330), (520, 470), (650, 340), (820, 430)], fill=(20, 40, 140), width=9)
    puffer = io.BytesIO()
    bild.save(puffer, format=art)
    return puffer.getvalue()


def hochladen(c, daten=None, name="unterschrift.jpg", einverstanden=True):
    form = {"datei": (io.BytesIO(daten or foto()), name)}
    if einverstanden:
        form["einverstanden"] = "1"
    return c.post("/profil/unterschrift", data=form, content_type="multipart/form-data")


def bilder_im_pdf(daten: bytes) -> int:
    return sum(len(seite.images) for seite in PdfReader(io.BytesIO(daten)).pages)


def pdf_text(daten: bytes) -> str:
    return "\n".join(seite.extract_text() for seite in PdfReader(io.BytesIO(daten)).pages)


def test_aufbereiten_schneidet_zu_und_macht_hintergrund_durchsichtig():
    png = unterschrift.aufbereiten(foto())
    bild = Image.open(io.BytesIO(png))
    assert bild.format == "PNG" and bild.mode == "RGBA"
    assert bild.width <= unterschrift.MAX_BREITE and bild.width < 1200 and bild.height < 400
    assert bild.getpixel((1, 1))[3] == 0                                   # Papier durchsichtig
    assert bild.getchannel("A").getextrema()[1] == 255                    # Tinte deckend
    # Blaue Tinte bleibt blau
    punkte = bild.load()
    r, g, b, a = max((punkte[x, y] for x in range(bild.width) for y in range(bild.height)), key=lambda p: p[3])
    assert b > r


def test_aufbereiten_lehnt_ungeeignetes_ab():
    with pytest.raises(ValueError, match="keine Unterschrift"):
        unterschrift.aufbereiten(foto(mit_strich=False))
    with pytest.raises(ValueError, match="kein gültiges Bild"):
        unterschrift.aufbereiten(b"%PDF-1.4 kein Bild")
    with pytest.raises(ValueError, match="leer"):
        unterschrift.aufbereiten(b"")
    # Durchsichtiges PNG (z. B. am Tablet gezeichnet) geht auch
    bild = Image.new("RGBA", (600, 300), (0, 0, 0, 0))
    ImageDraw.Draw(bild).line([(50, 200), (300, 80), (550, 220)], fill=(0, 0, 0, 255), width=6)
    puffer = io.BytesIO()
    bild.save(puffer, format="PNG")
    assert Image.open(io.BytesIO(unterschrift.aufbereiten(puffer.getvalue()))).width < 600


def test_hochladen_nur_mit_einverstaendnis_und_nur_eigene(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    con = db(app)
    hochladen(erika, einverstanden=False)
    assert con.execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 0
    hochladen(erika, name="unterschrift.gif")
    assert con.execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 0
    r = hochladen(erika)
    assert r.status_code == 302 and con.execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 1
    profil = erika.get("/profil").get_data(as_text=True)
    assert "Zustimmung zurückziehen und Unterschrift löschen" in profil
    assert 'name="einverstanden"' not in profil and 'name="datei"' not in profil   # kein zweites Hochladen
    r = erika.get("/profil/unterschrift.png")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.headers["Cache-Control"] == "no-store"
    assert admin.get("/profil/unterschrift.png").status_code == 404     # der Unternehmer sieht sie nicht
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    assert "hinterlegt" in admin.get(f"/benutzer/{eid}").get_data(as_text=True)
    erika.post("/profil/unterschrift/loeschen")
    assert con.execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM protokoll WHERE aktion LIKE 'Unterschrift%'").fetchone()[0] == 2


def test_eigene_abrechnung_mit_ort_datum_und_unterschrift(app):
    admin = admin_einrichten(app)
    hochladen(admin)
    reise(admin, ziel="Berlin")
    seite = admin.get("/abrechnung?monat=2026-03").get_data(as_text=True)
    assert 'name="ort"' in seite and 'name="datum"' in seite and "Meine Unterschrift einsetzen" in seite
    heute = date.today().isoformat()
    # Vorschau mit Unterschrift
    r = admin.get(f"/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31&ort=Musterstadt&datum={heute}&unterschrift=1")
    assert r.mimetype == "application/pdf" and bilder_im_pdf(r.data) == 1
    # Datum vor dem Reiseende geht nicht
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "ort": "Musterstadt",
                                              "datum": "2026-03-05", "unterschrift": "1"})
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 0
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "ort": "Musterstadt",
                                              "datum": heute, "unterschrift": "1"})
    a = con.execute("SELECT * FROM abrechnungen").fetchone()
    assert a["ort"] == "Musterstadt" and a["unterschrieben_am"] == heute
    assert json.loads(a["unterschrift_json"]) == {"reisende": True, "arbeitgeber": None}
    datei = app.config["DATEN"] + "/abrechnungen/" + a["pdf"]
    with open(datei, "rb") as f:
        inhalt = f.read()
    assert f"Musterstadt, {date.today():%d.%m.%Y}" in pdf_text(inhalt) and bilder_im_pdf(inhalt) == 1
    # Beim nächsten Mal ist der Ort vorgeschlagen
    reise(admin, tag="2026-04-14", ziel="Köln")
    assert 'value="Musterstadt"' in admin.get("/abrechnung?monat=2026-04").get_data(as_text=True)
    # Unterschrift löschen ändert die fertige Abrechnung nicht
    admin.post("/profil/unterschrift/loeschen")
    with open(datei, "rb") as f:
        assert f.read() == inhalt


def test_ohne_angaben_bleibt_alles_zum_ausfuellen(app):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "ort": "", "datum": ""})
    con = db(app)
    a = con.execute("SELECT * FROM abrechnungen").fetchone()
    assert a["ort"] is None and a["unterschrieben_am"] is None
    with open(app.config["DATEN"] + "/abrechnungen/" + a["pdf"], "rb") as f:
        assert bilder_im_pdf(f.read()) == 0


def test_mitarbeiter_abrechnung_mit_beiden_unterschriften(app):
    admin = admin_einrichten(app)
    hochladen(admin)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    hochladen(erika, foto(art="PNG"), name="erika.png")
    reise(erika, ziel="München")
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    einreichen_und_freigeben(erika, admin, eid)
    seite = admin.get(f"/abrechnung?monat=2026-03&fuer={eid}").get_data(as_text=True)
    assert "Unterschrift von Erika Musterfrau einsetzen" in seite and "Meine Unterschrift als Arbeitgeber" in seite
    gestern = (date.today() - timedelta(days=1)).isoformat()
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid),
                                              "ort": "Musterstadt", "datum": gestern, "unterschrift": "1",
                                              "unterschrift_ag": "1"})
    a = con.execute("SELECT * FROM abrechnungen").fetchone()
    assert json.loads(a["unterschrift_json"]) == {"reisende": True, "arbeitgeber": "admin"}
    with open(app.config["DATEN"] + "/abrechnungen/" + a["pdf"], "rb") as f:
        inhalt = f.read()
    assert bilder_im_pdf(inhalt) == 2 and pdf_text(inhalt).count("Musterstadt,") == 2


def test_mitarbeiter_vorschau_ohne_fremde_unterschrift(app):
    """Nur wer die Abrechnung erstellt, setzt Ort, Datum und Unterschriften – die Vorschau der Mitarbeiter bleibt leer."""
    admin = admin_einrichten(app)
    hochladen(admin)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, ziel="München")
    r = erika.get("/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31&ort=X&datum=2026-04-01&unterschrift_ag=1")
    assert r.mimetype == "application/pdf" and bilder_im_pdf(r.data) == 0


def test_unterschrift_kommt_mit_der_sicherung(app):
    admin = admin_einrichten(app)
    hochladen(admin)
    zip_daten = admin.get("/sicherung/herunterladen").data
    admin.post("/profil/unterschrift/loeschen")
    assert db(app).execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 0
    admin.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(zip_daten), "sicherung.zip")},
               content_type="multipart/form-data")
    assert db(app).execute("SELECT COUNT(*) FROM unterschriften").fetchone()[0] == 1


def test_neue_unterschrift_erst_nach_dem_loeschen(app):
    admin = admin_einrichten(app)
    hochladen(admin)
    con = db(app)
    vorher = con.execute("SELECT bild FROM unterschriften").fetchone()[0]
    hochladen(admin, foto(art="PNG", breite=900), name="neu.png")
    assert con.execute("SELECT bild FROM unterschriften").fetchone()[0] == vorher           # nicht überschrieben
    assert "zuerst die Zustimmung zurückziehen" in admin.get("/profil").get_data(as_text=True)
    r = admin.post("/profil/unterschrift/loeschen", follow_redirects=True)
    seite = r.get_data(as_text=True)
    assert "Zustimmung zurückgezogen" in seite and 'name="einverstanden"' in seite and 'name="datei"' in seite
    assert json.loads(con.execute("SELECT details FROM protokoll WHERE aktion = 'Unterschrift gelöscht'")
                      .fetchone()[0]) == {"zustimmung": "zurückgezogen"}
    hochladen(admin, foto(art="PNG", breite=900), name="neu.png")
    assert con.execute("SELECT bild FROM unterschriften").fetchone()[0] != vorher
