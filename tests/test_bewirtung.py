"""Bewirtungsbelege: Pflichtangaben, Festschreiben als elektronische Unterschrift, Freigabe (Vier-Augen-Prinzip),
PDF mit Vermerk, Storno, Rechte der Rollen und Sicherung."""
import hashlib
import io
import re
import zipfile
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw
from pypdf import PdfReader

from rk import bewirtung as bw
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen
from test_unterschrift import bilder_im_pdf, hochladen, pdf_text

GESTERN = (date.today() - timedelta(days=1)).isoformat()


def andere_unterschrift() -> bytes:
    """Zweite, anders aussehende Unterschrift (gleiche Bilder legt ReportLab im PDF nur einmal ab)."""
    bild = Image.new("RGB", (900, 500), (240, 240, 236))
    ImageDraw.Draw(bild).line([(100, 300), (300, 120), (420, 380), (760, 160)], fill=(10, 10, 10), width=11)
    puffer = io.BytesIO()
    bild.save(puffer, format="PNG")
    return puffer.getvalue()


def beleg(**anders) -> dict:
    daten = {"tag": GESTERN, "land": "Deutschland", "lokal": "Restaurant Zur Post",
             "anschrift": "Hauptstraße 5, 12345 Musterstadt", "selbst_dabei": "1",
             "teilnehmer": "Erika Mustermann, Beispiel AG\nPetra Muster", "anlass": "Abstimmung Abnahme Messanlage",
             "waehrung": "EUR", "betrag": "86,50", "trinkgeld": "", "trinkgeld_nachweis": "", "betrag_eur": "",
             "zahlart": "firma", "rechnung_nr": "4711"}
    daten.update(anders)
    return {k: v for k, v in daten.items() if v is not None}


def anlegen(client, **anders):
    return client.post("/bewirtung/neu", data=beleg(**anders))


def zeile(app, nr="BWB-%"):
    con = db(app)
    try:
        z = con.execute("SELECT * FROM bewirtungen WHERE nr LIKE ? ORDER BY id DESC", (nr,)).fetchone()
        return dict(z) if z else None
    finally:
        con.close()


def meldungen(client, pfad) -> str:
    return " ".join(re.findall(r'class="meldung meldung-\w+">([^<]*)', client.get(pfad).get_data(as_text=True)))


def datei(app, name) -> Path:
    return Path(app.config["DATEN"]) / "bewirtungen" / name


def test_teilnehmer_und_betraege():
    assert bw.teilnehmer_aus_text("Erika Mustermann, Beispiel AG, Abt. Einkauf\n\n  Max\t Muster ") == [
        {"name": "Erika Mustermann", "firma": "Beispiel AG, Abt. Einkauf"}, {"name": "Max Muster", "firma": ""}]
    z = {"betrag": 12340, "trinkgeld": 1000, "waehrung": "CHF", "betrag_eur": 14012, "selbst_dabei": 1,
         "teilnehmer_json": '[{"name": "A", "firma": ""}, {"name": "B", "firma": "C"}]'}
    assert bw.gesamt(z) == 13340 and bw.gesamt_eur(z) == 14012 and bw.anzahl_personen(z) == 3
    assert bw.geld(13340, "CHF") == "133,40 CHF" and bw.geld(8650) == "86,50 €"
    assert bw.gesamt_eur(dict(z, waehrung="EUR")) == 13340


def test_unternehmer_ablauf_pdf_und_storno(app):
    admin = admin_einrichten(app)
    assert admin.get("/bewirtung").status_code == 200
    assert "Bewirtung</a>" in admin.get("/").get_data(as_text=True)          # Menüpunkt
    r = anlegen(admin)
    assert r.status_code == 302 and r.location.endswith("/bewirtung/1")
    z = zeile(app)
    assert z["nr"] == f"BWB-{GESTERN[:4]}-001" and z["status"] == "entwurf" and z["betrag"] == 8650
    seite = admin.get("/bewirtung/1").get_data(as_text=True)
    assert "Festschreiben und unterschreiben" in seite and "Erika Mustermann, Beispiel AG" in seite
    vorschau = admin.get("/bewirtung/1/vorschau.pdf")
    assert vorschau.status_code == 200 and "VORSCHAU" in pdf_text(vorschau.data)
    assert admin.get("/bewirtung/1/beleg.pdf").status_code == 404            # PDF erst nach dem Festschreiben

    admin.post("/bewirtung/1/festschreiben", data={})
    z = zeile(app)
    assert z["status"] == "freigegeben" and z["festgeschrieben_am"] and z["freigegeben_von"] == "admin"
    pfad = datei(app, z["pdf"])
    assert z["pdf"] == f"{z['nr']}_Bewirtungsbeleg_{GESTERN}.pdf" and pfad.is_file()
    assert hashlib.sha256(pfad.read_bytes()).hexdigest() == z["pdf_pruefsumme"]
    text = pdf_text(admin.get("/bewirtung/1/beleg.pdf").data)
    for erwartet in ("Bewirtungsbeleg", "Abstimmung Abnahme Messanlage", "Erika Mustermann, Beispiel AG",
                     "Petra Muster", "86,50 €", "Restaurant Zur Post", "Nr. 4711", "elektronisch unterschrieben",
                     "Max Admin", "Muster GmbH"):
        assert erwartet in text, erwartet
    assert "VORSCHAU" not in text and "Sachlich geprüft" not in text

    # Festgeschrieben: nicht mehr änderbar, nicht löschbar
    admin.post("/bewirtung/1", data=beleg(anlass="Geändert"))
    assert zeile(app)["anlass"] == "Abstimmung Abnahme Messanlage"
    admin.post("/bewirtung/1/loeschen", data={})
    assert zeile(app) is not None
    assert admin.get("/bewirtung/1/vorschau.pdf").status_code == 404

    # Storno: Original bleibt, Kopie mit Vermerk
    admin.post("/bewirtung/1/stornieren", data={"grund": "falscher Betrag"})
    z = zeile(app)
    assert z["status"] == "storniert" and z["storno_grund"] == "falscher Betrag" and z["pdf_storno"]
    assert datei(app, z["pdf"]).read_bytes() == pfad.read_bytes()
    assert "STORNIERT" in pdf_text(admin.get("/bewirtung/1/beleg.pdf").data)
    assert "STORNIERT" not in pdf_text(admin.get("/bewirtung/1/beleg.pdf?original=1").data)
    # Kopie zum Korrigieren
    seite = admin.get("/bewirtung/neu?kopie=1").get_data(as_text=True)
    assert "Kopie von Bewirtungsbeleg" in seite and "Restaurant Zur Post" in seite
    admin.post("/bewirtung/neu", data=dict(beleg(betrag="96,50"), kopie_von="1"))
    neu = zeile(app)
    assert neu["nr"].endswith("-002") and neu["kopie_von"] == 1 and neu["betrag"] == 9650
    aktionen = [z[0] for z in db(app).execute("SELECT aktion FROM protokoll WHERE objekt LIKE 'BWB-%' ORDER BY id")]
    assert aktionen[:4] == ["Bewirtungsbeleg angelegt", "Bewirtungsbeleg freigegeben", "Bewirtungsbeleg storniert",
                            "Bewirtungsbeleg angelegt"]


def test_pflichtangaben_und_hinweise(app):
    admin = admin_einrichten(app)
    for anders, text in (({"lokal": ""}, "Namen des Lokals"), ({"anschrift": ""}, "Anschrift des Lokals"),
                         ({"teilnehmer": " \n "}, "bewirteten Personen"), ({"anlass": ""}, "Anlass der Bewirtung"),
                         ({"tag": ""}, "Tag der Bewirtung"), ({"betrag": ""}, "Rechnungsbetrag angeben"),
                         ({"betrag": "abc"}, "keine gültige Zahl"), ({"waehrung": "Franken"}, "drei Buchstaben"),
                         ({"waehrung": "CHF"}, "Gesamtbetrag in Euro"), ({"trinkgeld": "5"}, "Trinkgeld nachgewiesen"),
                         ({"handschriftlich": "1"}, "handschriftlichen Rechnung bitte begründen"),
                         ({"tag": (date.today() + timedelta(days=5)).isoformat()}, "in der Zukunft"),
                         ({"teilnehmer": ", Beispiel AG"}, "braucht einen Namen")):
        r = anlegen(admin, **anders)
        assert r.status_code == 200 and text in r.get_data(as_text=True), text
    assert zeile(app) is None
    # Allgemeiner Anlass und Trinkgeld ohne Nachweis: Hinweis, aber gespeichert
    r = anlegen(admin, anlass="Geschäftsessen", trinkgeld="5", trinkgeld_nachweis="keiner")
    hinweise = meldungen(admin, r.location)
    assert "sehr allgemein" in hinweise and "Ohne Nachweis" in hinweise
    # Fremde Währung mit Euro-Betrag, handschriftlich mit Begründung
    anlegen(admin, land="Schweiz", waehrung="chf", betrag="123,40", trinkgeld="10", trinkgeld_nachweis="kartenbeleg",
            betrag_eur="140,12", handschriftlich="1", begruendung="Kleines Lokal ohne Kasse")
    z = zeile(app)
    assert (z["waehrung"], z["betrag"], z["trinkgeld"], z["betrag_eur"]) == ("CHF", 12340, 1000, 14012)
    admin.post(f"/bewirtung/{z['id']}/festschreiben", data={})
    text = pdf_text(admin.get(f"/bewirtung/{z['id']}/beleg.pdf").data)
    assert "133,40 CHF" in text and "140,12 €" in text and "Kleines Lokal ohne Kasse" in text


def test_zeitnah_hinweis_beim_festschreiben(app):
    admin = admin_einrichten(app)
    anlegen(admin, tag=(date.today() - timedelta(days=bw.ZEITNAH_TAGE + 6)).isoformat())
    r = admin.post("/bewirtung/1/festschreiben", data={})
    assert "Tage zurück" in meldungen(admin, r.location)
    assert zeile(app)["status"] == "freigegeben"


def test_mitarbeiter_schreibt_fest_unternehmer_gibt_frei(app):
    admin = admin_einrichten(app)
    hochladen(admin, andere_unterschrift(), "chef.png")
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    hochladen(erika)
    assert "Bewirtung</a>" in erika.get("/").get_data(as_text=True)
    r = erika.post("/bewirtung/neu", data=dict(beleg(zahlart="privat"), festschreiben="1"))
    z = zeile(app)
    assert z["status"] == "festgeschrieben" and z["nutzer_id"] != 1 and not z["pdf"]
    assert "wartet jetzt auf die Freigabe" in meldungen(erika, r.location)
    assert erika.get(f"/bewirtung/{z['id']}/beleg.pdf").status_code == 404
    assert erika.get(f"/bewirtung/{z['id']}/vorschau.pdf").status_code == 200
    assert erika.post(f"/bewirtung/{z['id']}/freigeben", data={}).status_code == 403   # nur Prüfer
    # Der Unternehmer sieht den Beleg in der Freigabe und gibt ihn frei
    seite = admin.get("/freigabe").get_data(as_text=True)
    assert "Bewirtungsbelege" in seite and z["nr"] in seite and 'class="zaehler"' in seite
    admin.post(f"/bewirtung/{z['id']}/freigeben", data={})
    z = zeile(app)
    assert z["status"] == "freigegeben" and z["freigegeben_von"] == "admin"
    daten = erika.get(f"/bewirtung/{z['id']}/beleg.pdf").data
    text = pdf_text(daten)
    assert "Sachlich geprüft und freigegeben" in text and "Max Admin" in text and "Erika Musterfrau" in text
    assert bilder_im_pdf(daten) == 2                                  # beide Unterschriften
    # Erstattung nur durch Unternehmer, nur bei privat bezahlt
    assert erika.post(f"/bewirtung/{z['id']}/erstattet", data={"erstattet": "1"}).status_code == 403
    admin.post(f"/bewirtung/{z['id']}/erstattet", data={"erstattet": "1"})
    assert zeile(app)["erstattet_am"] == date.today().isoformat()
    # Erstattet: kein Storno, bis der Vermerk zurückgenommen ist
    admin.post(f"/bewirtung/{z['id']}/stornieren", data={})
    assert zeile(app)["status"] == "freigegeben"
    # Mitarbeiter stornieren freigegebene Belege nicht selbst
    admin.post(f"/bewirtung/{z['id']}/erstattet", data={"erstattet": "0"})
    erika.post(f"/bewirtung/{z['id']}/stornieren", data={})
    assert zeile(app)["status"] == "freigegeben"


def test_unterschrift_nur_mit_hinterlegter_unterschrift_beim_festschreiben(app):
    admin = admin_einrichten(app)
    anlegen(admin)
    admin.post("/bewirtung/1/festschreiben", data={})
    assert bilder_im_pdf(admin.get("/bewirtung/1/beleg.pdf").data) == 0
    hochladen(admin)          # später hinterlegt: der fertige Beleg bleibt, wie er war
    assert bilder_im_pdf(admin.get("/bewirtung/1/beleg.pdf").data) == 0
    anlegen(admin)
    admin.post("/bewirtung/2/festschreiben", data={})
    assert bilder_im_pdf(admin.get("/bewirtung/2/beleg.pdf").data) == 1


def test_rechte_und_vier_augen(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistenz", rolle="assistenz")
    mitarbeiter_anlegen(admin, "otto", "Otto Normal")
    erika, anna, otto = als(app, "erika"), als(app, "anna"), als(app, "otto")
    anlegen(erika)
    eid = zeile(app)["id"]
    # Entwurf: nur Erika und der Unternehmer sehen ihn; ändern und unterschreiben kann nur Erika
    assert otto.get(f"/bewirtung/{eid}").status_code == 404
    assert anna.get(f"/bewirtung/{eid}").status_code == 404
    assert admin.get(f"/bewirtung/{eid}").status_code == 200
    r = admin.post(f"/bewirtung/{eid}", data=beleg(anlass="Vom Chef geändert"))
    assert "Nur Erika Musterfrau selbst" in meldungen(admin, r.location)
    admin.post(f"/bewirtung/{eid}/festschreiben", data={})
    assert zeile(app)["status"] == "entwurf" and zeile(app)["anlass"] == "Abstimmung Abnahme Messanlage"
    erika.post(f"/bewirtung/{eid}/festschreiben", data={})
    # Festgeschrieben: die Assistenz sieht und entscheidet, Otto weiter nicht
    assert anna.get(f"/bewirtung/{eid}").status_code == 200
    assert otto.get(f"/bewirtung/{eid}").status_code == 404
    # Eigener Beleg der Assistenz: nie selbst freigeben
    anlegen(anna, festschreiben="1")
    aid = zeile(app)["id"]
    assert zeile(app)["status"] == "festgeschrieben"
    anna.post(f"/bewirtung/{aid}/freigeben", data={})
    assert zeile(app)["status"] == "festgeschrieben"
    abschnitt = anna.get("/freigabe").get_data(as_text=True).split('id="bewirtungen"')[1]
    assert zeile(app, "%-001")["nr"] in abschnitt and zeile(app)["nr"] not in abschnitt
    anna.post(f"/bewirtung/{eid}/freigeben", data={})
    con = db(app)
    assert con.execute("SELECT status, freigegeben_von FROM bewirtungen WHERE id = ?", (eid,)).fetchone()[:] == \
        ("freigegeben", "anna")
    text = pdf_text(erika.get(f"/bewirtung/{eid}/beleg.pdf").data)
    assert "Anna Assistenz (Assistenz)" in text
    # Liste: jede Person sieht nur ihre eigenen Belege, der Unternehmer auf Wunsch alle
    assert "Restaurant Zur Post" not in otto.get("/bewirtung").get_data(as_text=True)
    assert admin.get("/bewirtung?wer=alle").get_data(as_text=True).count('class="reise-link"') == 2
    # Wer Belege hat, bleibt als Benutzer erhalten
    otto_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'otto'").fetchone()[0]
    anlegen(otto)
    admin.post(f"/benutzer/{otto_id}/loeschen", data={})
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE benutzername = 'otto'").fetchone()[0] == 1


def test_entwurf_loeschen(app):
    admin = admin_einrichten(app)
    anlegen(admin)
    r = admin.post("/bewirtung/1/loeschen", data={})
    assert r.status_code == 302 and zeile(app) is None
    eintrag = db(app).execute("SELECT aktion FROM protokoll WHERE objekt LIKE 'BWB-%' ORDER BY id DESC").fetchone()
    assert eintrag[0] == "Bewirtungsbeleg gelöscht"


def test_sicherung_mit_bewirtungsbelegen(app):
    admin = admin_einrichten(app)
    anlegen(admin)
    admin.post("/bewirtung/1/festschreiben", data={})
    name = zeile(app)["pdf"]
    inhalt = admin.get("/sicherung/herunterladen").data
    assert f"bewirtungen/{name}" in zipfile.ZipFile(io.BytesIO(inhalt)).namelist()
    datei(app, name).unlink()
    r = admin.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(inhalt), "s.zip")},
                   content_type="multipart/form-data")
    assert "1 Bewirtungsbeleg" in admin.get(r.location).get_data(as_text=True)
    assert datei(app, name).is_file() and zeile(app)["status"] == "freigegeben"


# ---------------------------------------------------------------- Anlagen (Runde 2)
from test_belegbild import beleg_foto, pdf_datei  # noqa: E402


def mit_dateien(client, pfad, dateien, **felder):
    daten = dict(felder)
    daten["dateien"] = [(io.BytesIO(inhalt), name) for name, inhalt in dateien]
    return client.post(pfad, data=daten, content_type="multipart/form-data")


def anlagen(app, bewirtung_id=None):
    con = db(app)
    try:
        sql, werte = "SELECT * FROM bewirtung_dateien", []
        if bewirtung_id is not None:
            sql, werte = sql + " WHERE bewirtung_id = ?", [bewirtung_id]
        return [dict(z) for z in con.execute(sql + " ORDER BY id", werte)]
    finally:
        con.close()


def seitenzahl(daten: bytes) -> int:
    return len(PdfReader(io.BytesIO(daten)).pages)


def test_foto_und_pdf_anhaengen_ecken_und_fertiges_pdf(app):
    admin = admin_einrichten(app)
    r = mit_dateien(admin, "/bewirtung/neu", [("rechnung.jpg", beleg_foto())], **beleg())
    meldung = meldungen(admin, r.location)
    assert "„rechnung.jpg“ angehängt" in meldung
    mit_dateien(admin, "/bewirtung/1", [("karte.pdf", pdf_datei(2))], **beleg(), anlage_art="kartenbeleg")
    foto, karte = anlagen(app, 1)
    assert (foto["art"], foto["typ"], foto["erkannt"]) == ("rechnung", "jpg", 1)
    assert (karte["art"], karte["typ"], karte["seiten"], karte["ansicht"]) == ("kartenbeleg", "pdf", 2, None)
    for name in (foto["original"], foto["ansicht"], foto["aufbereitet"], karte["original"]):
        assert datei(app, name).is_file(), name
    assert datei(app, foto["original"]).read_bytes() == beleg_foto()          # Original unverändert
    seite = admin.get("/bewirtung/1").get_data(as_text=True)
    assert "Ecken prüfen" in seite and "PDF, 2 Seiten" in seite and 'enctype="multipart/form-data"' in seite

    # Ecken-Seite: Vorschlag, von Hand ziehen, drehen, übernehmen
    seite = admin.get(f"/bewirtung/1/anlage/{foto['id']}").get_data(as_text=True)
    assert seite.count('class="ecke"') == 4 and "bewirtung.js" in seite
    for variante, mime in (("ansicht", "image/jpeg"), ("bild", "image/jpeg"), ("original", "image/jpeg")):
        r = admin.get(f"/bewirtung/1/anlage/{foto['id']}/{variante}")
        assert r.status_code == 200 and r.mimetype == mime, variante
    assert admin.get(f"/bewirtung/1/anlage/{karte['id']}/original").mimetype == "application/pdf"
    assert admin.get(f"/bewirtung/1/anlage/{karte['id']}").status_code == 404     # PDFs haben keine Ecken
    eigene = "[[0.1, 0.1], [0.6, 0.1], [0.6, 0.9], [0.1, 0.9]]"            # hochkant
    admin.post(f"/bewirtung/1/anlage/{foto['id']}", data={"aktion": "rechts", "ecken": eigene})
    neu = anlagen(app, 1)[0]
    assert neu["drehung"] == 90 and neu["ecken_json"] == eigene
    bild = Image.open(datei(app, neu["aufbereitet"]))
    assert bild.width > bild.height                                           # gedreht: quer
    r = admin.post(f"/bewirtung/1/anlage/{foto['id']}", data={"aktion": "speichern", "ecken": eigene, "farbe": "1"})
    assert r.location.endswith("/bewirtung/1#anlagen") and anlagen(app, 1)[0]["farbe"] == 1
    admin.post(f"/bewirtung/1/anlage/{foto['id']}", data={"aktion": "automatisch"})
    assert anlagen(app, 1)[0]["ecken_json"] != eigene

    # Vorschau und fertiges PDF: Eigenbeleg, Foto, zwei Seiten Kartenbeleg
    assert seitenzahl(admin.get("/bewirtung/1/vorschau.pdf").data) == 4
    admin.post("/bewirtung/1/festschreiben", data={})
    daten = admin.get("/bewirtung/1/beleg.pdf").data
    assert seitenzahl(daten) == 4
    text = pdf_text(daten)
    for erwartet in ("als Anlage beigefügt", "1. Rechnung (Foto, Seite 2)", "2. Kartenbeleg (PDF, Seiten 3–4)",
                     "Anlage 1 zu Bewirtungsbeleg BWB-", "Anlage 2 zu Bewirtungsbeleg BWB-", "Seite 2 von 2",
                     "Rechnung Seite 2"):
        assert erwartet in text, erwartet
    # Festgeschrieben: Anlagen bleiben, wie sie sind
    admin.post(f"/bewirtung/1/anlage/{foto['id']}", data={"aktion": "links"})
    admin.post(f"/bewirtung/1/anlage/{foto['id']}/entfernen", data={})
    mit_dateien(admin, "/bewirtung/1", [("noch.jpg", beleg_foto())], **beleg())
    assert len(anlagen(app, 1)) == 2 and anlagen(app, 1)[0]["drehung"] == 90
    assert "Ansehen" in admin.get("/bewirtung/1").get_data(as_text=True)


def test_ungeeignete_dateien_und_fehler_im_formular(app):
    admin = admin_einrichten(app)
    r = mit_dateien(admin, "/bewirtung/neu", [("bild.heic", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"),
                                              ("text.txt", b"hallo")], **beleg())
    meldung = meldungen(admin, r.location)
    assert "„bild.heic“ wurde nicht übernommen" in meldung and "HEIC" in meldung and "„text.txt“" in meldung
    assert anlagen(app) == [] and zeile(app) is not None
    # Fehler im Formular: Datei wird nicht übernommen, der Hinweis sagt es
    r = mit_dateien(admin, "/bewirtung/neu", [("rechnung.jpg", beleg_foto())], **beleg(lokal=""))
    assert "noch nicht übernommen" in r.get_data(as_text=True) and anlagen(app) == []
    # Ohne Foto der Rechnung: Hinweis beim Festschreiben
    r = admin.post("/bewirtung/1/festschreiben", data={})
    assert "kein Foto der Rechnung" in meldungen(admin, r.location)


def test_unsichere_erkennung_meldet_ecken_pruefen(app):
    admin = admin_einrichten(app)
    r = mit_dateien(admin, "/bewirtung/neu", [("hell.jpg", beleg_foto(hintergrund=(240, 240, 238), schatten=False))],
                    **beleg())
    assert "Ränder des Belegs nicht sicher erkannt" in meldungen(admin, r.location)
    assert anlagen(app)[0]["erkannt"] == 0
    assert "Ränder bitte prüfen" in admin.get("/bewirtung/1").get_data(as_text=True)
    admin.post(f"/bewirtung/1/anlage/{anlagen(app)[0]['id']}",
               data={"aktion": "speichern", "ecken": "[[0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]]"})
    assert anlagen(app)[0]["erkannt"] == 1                                    # von Hand bestätigt


def test_anlagen_entfernen_loeschen_und_kopieren(app):
    admin = admin_einrichten(app)
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", beleg_foto()), ("b.pdf", pdf_datei(1))], **beleg())
    a, b = anlagen(app, 1)
    admin.post(f"/bewirtung/1/anlage/{b['id']}/entfernen", data={})
    assert [x["id"] for x in anlagen(app, 1)] == [a["id"]] and not datei(app, b["original"]).exists()
    # Kopie übernimmt die Anlagen mit Ecken und Drehung
    admin.post(f"/bewirtung/1/anlage/{a['id']}", data={"aktion": "rechts", "ecken": "[[0.1, 0.1], [0.9, 0.1], "
                                                                                       "[0.9, 0.9], [0.1, 0.9]]"})
    admin.post("/bewirtung/1/festschreiben", data={})
    admin.post("/bewirtung/1/stornieren", data={})
    admin.post("/bewirtung/neu", data=dict(beleg(), kopie_von="1"))
    kopie = anlagen(app, 2)
    assert len(kopie) == 1 and kopie[0]["drehung"] == 90 and kopie[0]["original"] != a["original"]
    assert datei(app, kopie[0]["original"]).read_bytes() == datei(app, a["original"]).read_bytes()
    # Entwurf löschen: Anlagen samt Dateien weg
    admin.post("/bewirtung/2/loeschen", data={})
    assert anlagen(app, 2) == [] and not datei(app, kopie[0]["original"]).exists()
    assert datei(app, a["original"]).exists()                                 # die des stornierten Belegs bleiben


def test_anlagen_rechte(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "otto", "Otto Normal")
    erika, otto = als(app, "erika"), als(app, "otto")
    mit_dateien(erika, "/bewirtung/neu", [("a.jpg", beleg_foto())], **beleg())
    a = anlagen(app)[0]
    assert otto.get(f"/bewirtung/1/anlage/{a['id']}/original").status_code == 404
    assert otto.get(f"/bewirtung/1/anlage/{a['id']}").status_code == 404
    # Der Unternehmer sieht, ändert aber nicht
    seite = admin.get(f"/bewirtung/1/anlage/{a['id']}").get_data(as_text=True)
    assert 'class="ecke"' not in seite and "bewirtung.js" not in seite
    admin.post(f"/bewirtung/1/anlage/{a['id']}", data={"aktion": "rechts"})
    admin.post(f"/bewirtung/1/anlage/{a['id']}/entfernen", data={})
    assert anlagen(app)[0]["drehung"] == 0
    # Fremde Anlage über einen anderen Beleg: nicht zu finden
    anlegen(admin)
    assert admin.get(f"/bewirtung/2/anlage/{a['id']}/original").status_code == 404


def test_sicherung_mit_anlagen(app):
    admin = admin_einrichten(app)
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", beleg_foto())], **beleg())
    a = anlagen(app)[0]
    inhalt = admin.get("/sicherung/herunterladen").data
    namen = zipfile.ZipFile(io.BytesIO(inhalt)).namelist()
    assert all(f"bewirtungen/{a[k]}" in namen for k in ("original", "ansicht", "aufbereitet"))
    datei(app, a["original"]).unlink()
    admin.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(inhalt), "s.zip")},
               content_type="multipart/form-data")
    assert datei(app, a["original"]).is_file()


# ---------------------------------------------------------------- Reise und Mahlzeit (Runde 3)
from test_app import reise  # noqa: E402

VORGESTERN = (date.today() - timedelta(days=2)).isoformat()


def reise_id(app, ziel):
    return db(app).execute("SELECT id FROM reisen WHERE ziel = ?", (ziel,)).fetchone()[0]


def reise_tage(app, rid):
    import json
    return json.loads(db(app).execute("SELECT tage_json FROM reisen WHERE id = ?", (rid,)).fetchone()[0])


def kuerzung_am(app, nutzer_id, rid, tag):
    from rk.dienste import alle_reisen
    with app.app_context():
        x = next(x for x in alle_reisen(nutzer=nutzer_id) if x["id"] == rid)
    return next(t["kuerzung"] for t in x["ergebnis"]["tage"] if t["datum"] == tag)


def test_mitarbeiter_mahlzeit_in_reise_ankreuzen(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tag=VORGESTERN, ende_tag=GESTERN, ziel="Zürich")
    reise(admin, tag=VORGESTERN, ende_tag=GESTERN, ziel="Chefreise")
    rid, fremd = reise_id(app, "Zürich"), reise_id(app, "Chefreise")
    erika_id = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    assert "Zürich" in erika.get("/bewirtung/neu").get_data(as_text=True)
    # Passt nicht: fremde Reise, Tag außerhalb der Reise
    r = erika.post("/bewirtung/neu", data=beleg(reise_id=str(fremd), mahlzeit="m"))
    assert "gehört einer anderen Person" in r.get_data(as_text=True)
    r = erika.post("/bewirtung/neu", data=beleg(reise_id=str(rid), mahlzeit="m",
                                                tag=(date.today() - timedelta(days=5)).isoformat()))
    assert "liegt nicht in der Reise" in r.get_data(as_text=True)
    assert zeile(app) is None
    # Ohne Mahlzeit: Hinweis
    r = erika.post("/bewirtung/neu", data=beleg(reise_id=str(rid)))
    assert "Wähl noch die Mahlzeit" in meldungen(erika, r.location)
    erika.post("/bewirtung/1", data=beleg(reise_id=str(rid), mahlzeit="m"))
    seite = erika.get("/bewirtung/1").get_data(as_text=True)
    assert "noch nicht angekreuzt" in seite and "Mittagessen in der Reise ankreuzen" in seite
    assert kuerzung_am(app, erika_id, rid, GESTERN) == 0
    r = erika.post("/bewirtung/1/mahlzeit", data={})
    assert "in Reise R-" in meldungen(erika, r.location)
    assert reise_tage(app, rid)[GESTERN]["m"] is True
    assert kuerzung_am(app, erika_id, rid, GESTERN) == 1120               # 40 % von 28 €
    seite = erika.get("/bewirtung/1").get_data(as_text=True)
    assert "ist das Mittagessen am" in seite and "angekreuzt – die Verpflegungspauschale" in seite
    erika.post("/bewirtung/1/mahlzeit", data={})                           # schon angekreuzt: nichts passiert
    assert reise_tage(app, rid)[GESTERN] == {"m": True}
    # Die Reise zeigt den Beleg, das PDF die Reise
    assert "Bewirtungsbeleg <a href=\"/bewirtung/1\">BWB-" in erika.get(f"/reise/{rid}").get_data(as_text=True)
    text = pdf_text(erika.get("/bewirtung/1/vorschau.pdf").data)
    assert "Während der Reise" in text and "Zürich" in text and "Mittagessen" in text
    # Festgeschriebene Reise ohne angekreuzte Mahlzeit: Warnung statt Knopf
    erika.post("/bewirtung/neu", data=beleg(reise_id=str(rid), mahlzeit="a"))
    erika.post(f"/reise/{rid}/festschreiben", data={})
    seite = erika.get("/bewirtung/2").get_data(as_text=True)
    assert "schon festgeschrieben" in seite and "in der Reise ankreuzen" not in seite
    erika.post("/bewirtung/2/mahlzeit", data={})
    assert "a" not in reise_tage(app, rid)[GESTERN]
    # Nicht mitgegessen: keine Kürzung
    erika.post("/bewirtung/neu", data=beleg(reise_id=str(rid), mahlzeit="a", selbst_dabei=None))
    assert "nicht mitgegessen" in erika.get("/bewirtung/3").get_data(as_text=True)


def test_unternehmer_kuerzt_nicht_und_reise_loeschen(app):
    admin = admin_einrichten(app)
    reise(admin, tag=VORGESTERN, ende_tag=GESTERN, ziel="Chefreise")
    rid = reise_id(app, "Chefreise")
    seite = admin.get(f"/bewirtung/neu?reise={rid}").get_data(as_text=True)
    assert f'<option value="{rid}" selected>' in seite and f'value="{VORGESTERN}"' in seite
    admin.post("/bewirtung/neu", data=beleg(reise_id=str(rid), mahlzeit="m"))
    seite = admin.get("/bewirtung/1").get_data(as_text=True)
    assert "Bei Unternehmern kürzt eine Bewirtung die Verpflegungspauschale nicht" in seite
    assert "in der Reise ankreuzen" not in seite
    admin.post("/bewirtung/1/mahlzeit", data={})
    assert reise_tage(app, rid) == {}
    assert "Bewirtungsbeleg zu dieser Reise" in admin.get(f"/reise/{rid}").get_data(as_text=True)
    # Reise gelöscht: der Entwurf verliert den Verweis
    admin.post(f"/reise/{rid}/loeschen", data={})
    assert zeile(app)["reise_id"] is None


def test_festgeschriebene_reise_warnung_und_korrigierte_kopie(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tag=VORGESTERN, ende_tag=GESTERN, ziel="Zürich")
    alt = reise_id(app, "Zürich")
    erika.post(f"/reise/{alt}/festschreiben", data={})
    # Bewirtung erst danach erfasst und festgeschrieben
    erika.post("/bewirtung/neu", data=dict(beleg(reise_id=str(alt), mahlzeit="m"), festschreiben="1"))
    assert zeile(app)["status"] == "festgeschrieben"
    assert "schon festgeschrieben" in erika.get("/bewirtung/1").get_data(as_text=True)
    # Warnung an der Reise und überall, wo sie freigegeben werden kann
    warnung = "nicht angekreuzt – die Pauschale ist zu hoch"
    seite = erika.get(f"/reise/{alt}").get_data(as_text=True)
    assert warnung in seite and "Storniere die Reise und korrigiere eine Kopie" in seite
    seite = admin.get(f"/reise/{alt}").get_data(as_text=True)
    assert "Gib die Reise so nicht frei" in seite
    assert warnung in admin.get("/freigabe").get_data(as_text=True)
    erika_id = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    assert warnung in admin.get(f"/abrechnung?fuer={erika_id}").get_data(as_text=True)
    # Reise stornieren und als Kopie neu erfassen: der Beleg folgt der Kopie
    erika.post(f"/reise/{alt}/stornieren", data={"grund": "Mittagessen fehlt"})
    reise(erika, tag=VORGESTERN, ende_tag=GESTERN, ziel="Zürich Kopie", kopie_von=str(alt))
    neu = reise_id(app, "Zürich Kopie")
    assert db(app).execute("SELECT kopie_von FROM reisen WHERE id = ?", (neu,)).fetchone()[0] == alt
    seite = erika.get("/bewirtung/1").get_data(as_text=True)
    assert "(Kopie von R-" in seite and "Mittagessen in der Reise ankreuzen" in seite
    assert warnung in erika.get(f"/reise/{neu}").get_data(as_text=True)
    erika.post("/bewirtung/1/mahlzeit", data={})
    assert reise_tage(app, neu)[GESTERN]["m"] is True and reise_tage(app, alt) == {}
    seite = erika.get(f"/reise/{neu}").get_data(as_text=True)
    assert warnung not in seite and "Bewirtungsbeleg <a href=\"/bewirtung/1\">" in seite
    assert "Bewirtungsbeleg" not in erika.get(f"/reise/{alt}").get_data(as_text=True).split("Verlauf")[-1]
    # Das PDF nennt die gültige Reise
    nr_neu = db(app).execute("SELECT nr FROM reisen WHERE id = ?", (neu,)).fetchone()[0]
    admin.post("/bewirtung/1/freigeben", data={})
    assert nr_neu in pdf_text(admin.get("/bewirtung/1/beleg.pdf").data)


def test_stornierte_reise_ohne_kopie(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tag=VORGESTERN, ende_tag=GESTERN, ziel="Zürich")
    rid = reise_id(app, "Zürich")
    erika.post("/bewirtung/neu", data=beleg(reise_id=str(rid), mahlzeit="m"))
    erika.post(f"/reise/{rid}/festschreiben", data={})
    erika.post(f"/reise/{rid}/stornieren", data={})
    seite = erika.get("/bewirtung/1").get_data(as_text=True)
    assert "ist storniert – wähl die gültige Reise" in seite
    erika.post("/bewirtung/1/festschreiben", data={})
    assert "es gibt keine gültige Kopie" in erika.get("/bewirtung/1").get_data(as_text=True)


def test_hilfe_und_ueber_nennen_bewirtungsbelege(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    u = admin.get("/hilfe").get_data(as_text=True)
    for wort in ('href="#bewirtung"', 'id="bewirtung"', "Festschreiben und unterschreiben", "Ecken prüfen",
                 "Belege von Mitarbeitern gibst du", "Bewirtungsbelege</strong> öffnest du", "Maximale Kompatibilität"):
        assert wort in u, wort
    n = erika.get("/hilfe").get_data(as_text=True)
    assert 'id="bewirtung"' in n and "Dein Arbeitgeber gibt den Beleg frei" in n and "Belege von Mitarbeitern" not in n
    s = admin.get("/ueber").get_data(as_text=True)
    assert "Bewirtungsbelege enthalten die Namen" in s and "BMF-Schreiben vom 19. November 2025" in s


def test_statistik_mit_bewirtungen(app):
    from rk import statistik
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    jahr = GESTERN[:4]
    leer = admin.get(f"/statistik?jahr={jahr}").get_data(as_text=True)
    assert "noch keine Reisen und keine Bewirtungen" in leer and 'id="bw-titel"' not in leer
    anlegen(admin)                                                        # 86,50 €, 3 Personen am Tisch
    anlegen(admin, lokal="Café Muster", betrag="40,00", trinkgeld="5,00", trinkgeld_nachweis="rechnung")
    anlegen(admin, lokal="Café Muster", betrag="1000,00")
    storno = zeile(app)
    admin.post(f"/bewirtung/{storno['id']}/festschreiben", data={})
    admin.post(f"/bewirtung/{storno['id']}/stornieren", data={"grund": "doppelt erfasst"})
    assert zeile(app)["status"] == "storniert"
    anlegen(erika, zahlart="privat", lokal="Gasthof Linde")

    # Eigene Auswertung: ohne stornierte Belege und ohne die der Mitarbeiter
    seite = admin.get("/statistik").get_data(as_text=True)
    assert f"Statistik {jahr}" in seite and "Meine Auswertung</a>" in seite
    assert f"Für {jahr} sind noch keine Reisen erfasst." in seite
    teil = seite.split('id="bw-titel"')[1]
    for erwartet in ("<dt>Bewirtungskosten</dt><dd>131,50 €</dd>", "<dt>Bewirtungen</dt><dd>2</dd>",
                     "<dt>Personen am Tisch</dt><dd>6</dd>", "<dt>Durchschnitt je Person</dt><dd>21,92 €</dd>",
                     "<dt>Noch nicht freigegeben</dt><dd>2</dd>", "Restaurant Zur Post", "Café Muster", "#1baf7a"):
        assert erwartet in teil, erwartet
    assert "1.131,50" not in teil and "Gasthof Linde" not in teil and "Noch nicht erstattet" not in teil

    # Reiter Mitarbeiter: nur deren Belege, mit offener Erstattung je Person
    teil = admin.get(f"/statistik?jahr={jahr}&ansicht=mitarbeiter").get_data(as_text=True).split('id="bw-titel"')[1]
    assert "Noch nicht erstattet (1 Beleg)</dt><dd>86,50 €</dd>" in teil
    assert "Erika Musterfrau" in teil and "Gasthof Linde" in teil and "Café Muster" not in teil

    # Mitarbeiter sehen nur ihre eigenen Belege
    teil = erika.get(f"/statistik?jahr={jahr}").get_data(as_text=True).split('id="bw-titel"')[1]
    assert "Gasthof Linde" in teil and "Café Muster" not in teil and "<dt>Bewirtungen</dt><dd>1</dd>" in teil

    # Rangliste fasst den Rest unter „Weitere“ zusammen, mit Zahl der Bewirtungen
    rang = statistik._rangliste([{"name": str(i), "betrag": i, "anzahl": 1} for i in range(10)], "betrag", 8)
    assert rang["eintraege"][-1]["name"] == "Weitere (3)" and rang["eintraege"][-1]["anzahl"] == 3


def test_hundert_gaeste_ergeben_ein_pdf_ueber_mehrere_seiten(app):
    """Durchsicht 1.20.0, Befund 4: Die Gästeliste stand in einer einzigen Tabellenzelle. Ab etwa 60 Personen war sie
    höher als eine Seite – Vorschau und Festschreiben scheiterten, obwohl 100 Personen erlaubt sind."""
    admin = admin_einrichten(app)
    gaeste = "\n".join(f"Person Nummer {i} mit einem recht langen Namen, Firma {i} Messtechnik und Maschinenbau "
                       "GmbH & Co. KG in Musterstadt" for i in range(1, 101))
    anlegen(admin, teilnehmer=gaeste)
    z = zeile(app)
    r = admin.get(f"/bewirtung/{z['id']}/vorschau.pdf")
    assert r.status_code == 200 and r.data.startswith(b"%PDF")
    seiten = PdfReader(io.BytesIO(r.data)).pages
    text = "\n".join(s.extract_text() for s in seiten)
    assert len(seiten) >= 3 and "1. Person Nummer 1 " in text and "100. Person Nummer 100 " in text
    assert text.count("Bewirtete Personen") == 1 and "101 Personen" in text
    admin.post(f"/bewirtung/{z['id']}/festschreiben")
    admin.post(f"/bewirtung/{z['id']}/freigeben")
    z = zeile(app)
    assert z["status"] == "freigegeben" and z["pdf"]
