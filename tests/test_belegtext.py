"""Angaben aus der Rechnung übernehmen: erkannter Text auf Belegfotos (rk/belegtext.py, rk/static/belegtext.js).

Die Texterkennung selbst läuft im Browser (Tesseract.js). Geprüft wird hier, was der Server daraus macht (prüfen,
speichern, zum Stand des Fotos passen, Rechte), was die Seite dafür ausliefert und wie das Skript erkannte Zeilen
für die Felder bereinigt (mit Node.js, falls vorhanden)."""
import hashlib
import io
import json
import secrets
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from rk import belegtext, lizenzen
from rk.db import aktualisieren
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen
from test_belegbild import beleg_foto, pdf_datei
from test_bewirtung import anlagen, anlegen, beleg, mit_dateien

WURZEL = Path(__file__).resolve().parent.parent

ZEILEN = {"zeilen": [
    {"woerter": [{"t": "Ratskeller", "b": [0.1, 0.05, 0.4, 0.08], "c": 91.6},
                 {"t": "Musterstadt", "b": [0.42, 0.05, 0.8, 0.08], "c": 88}]},
    {"woerter": [{"t": "SUMME", "b": [0.1, 0.6, 0.3, 0.63], "c": 95}, {"t": "EUR", "b": [0.32, 0.6, 0.4, 0.63], "c": 90},
                 {"t": "65,90", "b": [0.7, 0.6, 0.9, 0.63], "c": 93}]},
]}


def senden(client, pfad, daten, pruefzeichen=True):
    """JSON wie das Skript schicken: Prüfzeichen im Header X-CSRF-Token."""
    with client.session_transaction() as sitzung:
        wert = sitzung.get("csrf") or secrets.token_urlsafe(32)
        sitzung["csrf"] = wert
    return client.post(pfad, data=json.dumps(daten), content_type="application/json",
                       headers={"X-CSRF-Token": wert} if pruefzeichen else {}, ohne_pruefzeichen=True)


def stand_von(client, pfad) -> str:
    return client.get(pfad).get_json()["stand"]


def test_aufbereiten_prueft_und_vereinheitlicht():
    zeilen = belegtext.aufbereiten({"zeilen": [
        {"woerter": [{"t": " Rats\u0000keller\n", "b": [0.4, 0.08, 0.1, 0.05], "c": 91.6},
                     {"t": "Muster", "b": [0.5, -0.2, 1.7, 0.1], "c": True}, {"t": "   ", "b": [0, 0, 1, 1], "c": 50}]},
        {"woerter": [{"t": "\u200b", "b": [0, 0, 1, 1], "c": 10}]},
    ]})
    assert zeilen == [{"text": "Ratskeller Muster", "b": [0.1, 0.0, 1.0, 0.1],
                       "woerter": [{"t": "Ratskeller", "b": [0.1, 0.05, 0.4, 0.08], "c": 92},
                                   {"t": "Muster", "b": [0.5, 0.0, 1.0, 0.1], "c": 0}]}]
    assert belegtext.aufbereiten({"zeilen": []}) == []
    riesig = belegtext.aufbereiten({"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1, 1], "c": 10 ** 400}]}]})
    assert riesig[0]["woerter"][0]["c"] == 0
    lang = belegtext.aufbereiten({"zeilen": [{"woerter": [{"t": "x" * 500, "b": [0, 0, 1, 1]}]}]})
    assert len(lang[0]["text"]) == belegtext.MAX_ZEICHEN
    for falsch in (None, [], {"zeilen": "x"}, {"zeilen": [{"woerter": "x"}]}, {"zeilen": [{"woerter": ["x"]}]},
                   {"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1]}]}]},
                   {"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1, float("nan")]}]}]},
                   {"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1, "1"]}]}]},
                   {"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1, 10 ** 400]}]}]},
                   {"zeilen": [{"woerter": []}] * (belegtext.MAX_ZEILEN + 1)},
                   {"zeilen": [{"woerter": [{"t": "a", "b": [0, 0, 1, 1]}] * (belegtext.MAX_WOERTER + 1)}]}):
        with pytest.raises(belegtext.TextFehler):
            belegtext.aufbereiten(falsch)


def test_text_speichern_laden_und_stand_des_fotos(app):
    admin = admin_einrichten(app)
    mit_dateien(admin, "/bewirtung/neu", [("rechnung.jpg", beleg_foto())], **beleg())
    a = anlagen(app, 1)[0]
    pfad = f"/bewirtung/1/anlage/{a['id']}/text"
    antwort = admin.get(pfad)
    assert antwort.status_code == 200 and antwort.get_json()["zeilen"] is None
    assert "no-store" in antwort.headers["Cache-Control"]
    stand = antwort.get_json()["stand"]
    # Erkannt auf einer anderen Fassung (Ecken inzwischen geändert): abgelehnt
    r = senden(admin, pfad, dict(ZEILEN, stand="0000000000"))
    assert r.status_code == 400 and "Seite neu" in r.get_json()["fehler"][0]
    assert senden(admin, pfad, {"stand": stand, "zeilen": "kaputt"}).status_code == 400
    # Unsinn und zu Großes: verständlich abgelehnt, auch ohne angekündigte Länge
    with admin.session_transaction() as sitzung:
        pz = sitzung["csrf"]
    tief = "[" * 100_000 + "]" * 100_000
    assert admin.post(pfad, data=tief, content_type="application/json", headers={"X-CSRF-Token": pz},
                      ohne_pruefzeichen=True).status_code == 400
    gross = json.dumps({"stand": stand, "zeilen": [], "x": "a" * (belegtext.MAX_ANFRAGE + 10)}).encode()
    assert admin.post(pfad, data=gross, content_type="application/json", headers={"X-CSRF-Token": pz},
                      ohne_pruefzeichen=True).status_code == 413
    ohne_laenge = admin.post(pfad, input_stream=io.BytesIO(gross), content_type="application/json",  # wie Waitress
                             headers={"X-CSRF-Token": pz, "Transfer-Encoding": "chunked"}, ohne_pruefzeichen=True,
                             environ_base={"wsgi.input_terminated": True})
    assert ohne_laenge.status_code == 413
    r = senden(admin, pfad, dict(ZEILEN, stand=stand))
    assert r.status_code == 200 and [z["text"] for z in r.get_json()["zeilen"]] == ["Ratskeller Musterstadt",
                                                                                    "SUMME EUR 65,90"]
    assert admin.get(pfad).get_json()["zeilen"] == r.get_json()["zeilen"]
    assert json.loads(anlagen(app, 1)[0]["text_json"])["stand"] == stand
    # Gleiche Fassung erneut erzeugt (Farbe aus wie vorher): Text bleibt; gedreht: Text passt nicht mehr und fällt weg
    admin.post(f"/bewirtung/1/anlage/{a['id']}", data={"aktion": "vorschau", "ecken": a["ecken_json"]})
    assert admin.get(pfad).get_json()["zeilen"] is not None
    admin.post(f"/bewirtung/1/anlage/{a['id']}", data={"aktion": "rechts", "ecken": a["ecken_json"]})
    neu = admin.get(pfad).get_json()
    assert neu["zeilen"] is None and neu["stand"] != stand and anlagen(app, 1)[0]["text_json"] is None


def test_kein_speichern_ohne_pruefzeichen_fremd_festgeschrieben_oder_pdf(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "otto", "Otto Normal")
    erika, otto = als(app, "erika"), als(app, "otto")
    mit_dateien(erika, "/bewirtung/neu", [("a.jpg", beleg_foto()), ("b.pdf", pdf_datei(1))], **beleg())
    foto, pdf = anlagen(app, 1)
    pfad = f"/bewirtung/1/anlage/{foto['id']}/text"
    stand = stand_von(erika, pfad)
    assert senden(erika, pfad, dict(ZEILEN, stand=stand), pruefzeichen=False).status_code == 400
    assert otto.get(pfad).status_code == 404 and senden(otto, pfad, dict(ZEILEN, stand=stand)).status_code == 404
    # Der Unternehmer sieht den Entwurf, speichert aber keinen Text darin
    assert admin.get(pfad).status_code == 200
    assert senden(admin, pfad, dict(ZEILEN, stand=stand)).status_code == 403
    assert erika.get(f"/bewirtung/1/anlage/{pdf['id']}/text").status_code == 404
    assert senden(erika, pfad, dict(ZEILEN, stand=stand)).status_code == 200
    erika.post("/bewirtung/1/festschreiben", data={})
    r = senden(erika, pfad, dict(ZEILEN, stand=stand))
    assert r.status_code == 403 and "festgeschrieben" in r.get_json()["fehler"][0]
    assert anlagen(app, 1)[0]["text_json"] is not None                         # der vorher gespeicherte bleibt


def test_seite_mit_knopf_fenster_skript_und_sicherheitsregel(app):
    admin = admin_einrichten(app)
    # Neuer Beleg: Fenster, Skript, Ablage und Feld für den vorab erkannten Text sind da (Angaben schon vor dem Speichern)
    seite = admin.get("/bewirtung/neu")
    html = seite.get_data(as_text=True)
    assert 'id="ocr-fenster"' in html and "belegtext.js" in html and "data-ocr-auswahl" in html
    assert 'data-vorschau="/bewirtung/foto-vorschau"' in html and 'name="ocr_vorab"' in html
    assert "data-ablage" in html and "data-dateien-behalten" in html and "data-ocr-anlage=" not in html
    assert "wasm-unsafe-eval" in seite.headers["Content-Security-Policy"]
    anlegen(admin)                                                             # ohne Foto: kein Knopf an einer Anlage
    seite = admin.get("/bewirtung/1")
    assert "data-ocr-anlage=" not in seite.get_data(as_text=True)
    assert "wasm-unsafe-eval" in seite.headers["Content-Security-Policy"]     # Entwurf: Seite darf es
    mit_dateien(admin, "/bewirtung/1", [("b.pdf", pdf_datei(1))], **beleg())   # nur PDF: auch nicht
    assert "data-ocr-anlage" not in admin.get("/bewirtung/1").get_data(as_text=True)
    mit_dateien(admin, "/bewirtung/1", [("a.jpg", beleg_foto())], **beleg())
    foto = anlagen(app, 1)[1]
    html = admin.get("/bewirtung/1").get_data(as_text=True)
    assert html.count("data-ocr-anlage=") == 1 and "Angaben übernehmen" in html and 'id="ocr-fenster"' in html
    assert f'data-ocr-text="/bewirtung/1/anlage/{foto["id"]}/text"' in html and "/static/belegtext.js?v=" in html
    assert 'data-ocr="/static/ocr/"' in html and f'data-daten="{belegtext.SPRACHDATEN}"' in html
    for name in ("lokal", "anschrift", "tag", "betrag", "trinkgeld", "rechnung_nr"):
        assert f'data-ocr-feld="{name}"' in html and f'name="{name}"' in html  # jedes Zielfeld gibt es im Formular
    # Festgeschrieben: kein Knopf, kein Skript, die strenge Regel
    admin.post("/bewirtung/1/festschreiben", data={})
    seite = admin.get("/bewirtung/1")
    html = seite.get_data(as_text=True)
    assert "data-ocr-anlage" not in html and "belegtext.js" not in html and "ocr-fenster" not in html
    assert "data-ablage" not in html and 'name="ocr_vorab"' not in html
    assert "wasm-unsafe-eval" not in seite.headers["Content-Security-Policy"]
    assert "wasm-unsafe-eval" not in admin.get("/bewirtung").headers["Content-Security-Policy"]


def test_kopie_uebernimmt_erkannten_text(app):
    admin = admin_einrichten(app)
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", beleg_foto())], **beleg())
    a = anlagen(app, 1)[0]
    pfad = f"/bewirtung/1/anlage/{a['id']}/text"
    senden(admin, pfad, dict(ZEILEN, stand=stand_von(admin, pfad)))
    admin.post("/bewirtung/1/festschreiben", data={})
    admin.post("/bewirtung/1/stornieren", data={})
    admin.post("/bewirtung/neu", data=dict(beleg(), kopie_von="1"))
    kopie = anlagen(app, 2)[0]
    zeilen = admin.get(f"/bewirtung/2/anlage/{kopie['id']}/text").get_json()["zeilen"]
    assert [z["text"] for z in zeilen] == ["Ratskeller Musterstadt", "SUMME EUR 65,90"]


def test_migration_ergaenzt_spalte(app):
    con = sqlite3.connect(f"{app.config['DATEN']}/reisekosten.sqlite")
    try:
        con.execute("ALTER TABLE bewirtung_dateien DROP COLUMN text_json")
        aktualisieren(con)
        assert "text_json" in {z[1] for z in con.execute("PRAGMA table_info(bewirtung_dateien)")}
    finally:
        con.close()


def test_dateien_der_texterkennung_und_lizenzen(app):
    """Was werkzeuge/ocr_holen.py ablegt, ist da, wird ausgeliefert und steht mit Lizenz auf der Über-Seite."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ocr_holen", WURZEL / "werkzeuge" / "ocr_holen.py")
    holen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(holen)
    ziele = [z for dateien in holen.DATEIEN.values() for z in dateien.values()]
    assert {"tesseract.min.js", "worker.min.js", "sprachen/deu.traineddata.gz", "sprachen/eng.traineddata.gz"} <= set(ziele)
    for ziel in ziele:
        assert (holen.ZIEL / ziel).stat().st_size > 50_000, ziel
    assert belegtext.SPRACHDATEN == holen.VERSIONEN["@tesseract.js-data/deu"] == holen.VERSIONEN["@tesseract.js-data/eng"]
    eintraege = {k["paket"]: k for k in lizenzen.KOMPONENTEN}
    assert eintraege["Tesseract.js"]["version"] == holen.VERSIONEN["tesseract.js"]
    assert eintraege["Tesseract (tesseract.js-core)"]["version"] == holen.VERSIONEN["tesseract.js-core"]
    for k in lizenzen.komponenten():
        if k["paket"].startswith("Tesseract"):
            assert k["texte"] and all("Apache License" in t["text"] or "Leptonica" in t["text"] or "MIT" in t["text"]
                                      for t in k["texte"]), k["paket"]
    admin = admin_einrichten(app)
    c = app.test_client()
    for ziel in ("worker.min.js", "kern/tesseract-core-simd-lstm.wasm.js", "sprachen/deu.traineddata.gz"):
        assert c.get(f"/static/ocr/{ziel}").status_code == 200
    ueber = admin.get("/ueber").get_data(as_text=True)
    assert "Tesseract.js" in ueber and "erkennt dein Browser selbst" in ueber


FAELLE = [
    ("betrag", "SUMME EUR 65,90", "65,90"), ("betrag", "Total 1,234.56 USD", "1234,56"), ("betrag", "Summe 65,9O", "65,90"),
    ("betrag", "Gesamt 1.200", "1200,00"), ("betrag", "EUR 12.50", "12,50"), ("betrag", "65 ,90 €", "65,90"),
    ("betrag", "1 234,56", "1234,56"), ("betrag", "MwSt 7% 4,31", "4,31"), ("betrag", "kein Betrag", ""),
    ("betrag", "Summe 65,90 Tisch 12", "65,90"), ("betrag", "Kartenzahlung 65,90 EUR Beleg 4711", "65,90"),
    ("betrag", "65,90 EUR 19% MwSt", "65,90"), ("betrag", "Rabatt .50", "0,50"), ("betrag", "Bar 100", "100,00"),
    ("betrag", "Summe 65,90 inkl. MwSt.19%", "65,90"), ("betrag", "65,90 Pos.12", "65,90"),
    ("betrag", "Gesamt 65,90 Tisch.12", "65,90"), ("betrag", "Summe 65,90 13.12.2026", "65,90"),
    ("betrag", "13.12.2026 19:42 Summe 65,90", "65,90"), ("betrag", "EUR .50", "0,50"),
    ("datum", "13.12.2026 19:42", "2026-12-13"), ("datum", "Datum: 13.12.26", "2026-12-13"),
    ("datum", "2026-12-13", "2026-12-13"), ("datum", "12/13/2026", "2026-12-13"), ("datum", "13/12/2026", "2026-12-13"),
    ("datum", "13. Dezember 2026", "2026-12-13"), ("datum", "Dec 13, 2026", "2026-12-13"),
    ("datum", "13.Okt.2026", "2026-10-13"), ("datum", "13.12.2O26", "2026-12-13"), ("datum", "31.02.2026", ""),
    ("datum", "Tel 0351 12345", ""),
    ("nummer", "Beleg-Nr. 2026-04711", "2026-04711"), ("nummer", "Rechnungsnummer: 4711", "4711"),
    ("nummer", "Rechnung: Nr. 4711", "4711"), ("nummer", "Invoice No: INV-2026-11", "INV-2026-11"),
    ("nummer", "Nordsee", "Nordsee"),
    ("text", "*** Ratskeller Musterstadt ***", "Ratskeller Musterstadt"), ("text", " - Marktplatz 1 - ", "Marktplatz 1"),
]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js fehlt – das Skript lässt sich hier nicht prüfen")
def test_skript_bereinigt_erkannte_zeilen():
    skript = WURZEL / "rk" / "static" / "belegtext.js"
    code = ("const B = require(process.argv[1]); const f = JSON.parse(process.argv[2]);"
            "process.stdout.write(JSON.stringify(f.map(x => B.fuer(x[0], x[1]))));")
    ergebnis = subprocess.run(["node", "-e", code, str(skript), json.dumps(FAELLE)], capture_output=True, text=True,
                              timeout=60, check=True)
    assert list(zip([f[1] for f in FAELLE], json.loads(ergebnis.stdout))) == [(f[1], f[2]) for f in FAELLE]


def test_foto_vorschau_vor_dem_speichern(app):
    """„Angaben übernehmen“ vor dem Speichern: Der Server bereitet das gewählte Foto auf wie beim Anhängen, speichert
    aber nichts. Der Stand ist derselbe, den die Anlage danach bekommt."""
    admin = admin_einrichten(app)
    foto = beleg_foto()
    with admin.session_transaction() as sitzung:
        pz = sitzung["csrf"]
    def vorschau(dateien, pruefzeichen=True):
        return admin.post("/bewirtung/foto-vorschau", data=dateien, content_type="multipart/form-data",
                          headers={"X-CSRF-Token": pz} if pruefzeichen else {}, ohne_pruefzeichen=True)
    r = vorschau({"datei": (io.BytesIO(foto), "rechnung.jpg")})
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data[:3] == b"\xff\xd8\xff"
    assert "no-store" in r.headers["Cache-Control"]
    stand = r.headers["X-PauschPilot-Stand"]
    pruefsumme = r.headers["X-PauschPilot-Pruefsumme"]
    assert pruefsumme == hashlib.sha256(foto).hexdigest()
    assert anlagen(app) == [] and admin.get("/bewirtung").status_code == 200   # nichts gespeichert
    r = vorschau({"datei": (io.BytesIO(pdf_datei(1)), "r.pdf")})
    assert r.status_code == 400 and "PDF" in r.get_json()["fehler"][0]
    assert vorschau({"datei": (io.BytesIO(b"kein Bild"), "x.jpg")}).status_code == 400
    assert vorschau({}).status_code == 400
    assert vorschau({"datei": (io.BytesIO(foto), "rechnung.jpg")}, pruefzeichen=False).status_code == 400
    # Abgemeldet: zur Anmeldung
    fremd = app.test_client()
    assert fremd.post("/bewirtung/foto-vorschau", data={}, ohne_pruefzeichen=True).status_code in (302, 400)
    # Dasselbe Foto als Anlage gespeichert: gleicher Stand, und der vorab erkannte Text kommt mit
    vorab = [{"pruefsumme": pruefsumme, "stand": stand, "zeilen": ZEILEN["zeilen"]}]
    mit_dateien(admin, "/bewirtung/neu", [("rechnung.jpg", foto)], **beleg(ocr_vorab=json.dumps(vorab)))
    a = anlagen(app, 1)[0]
    zeilen = admin.get(f"/bewirtung/1/anlage/{a['id']}/text").get_json()
    assert zeilen["stand"] == stand and [z["text"] for z in zeilen["zeilen"]] == ["Ratskeller Musterstadt", "SUMME EUR 65,90"]


def test_vorab_text_nur_bei_passender_datei(app):
    admin = admin_einrichten(app)
    foto = beleg_foto()
    with admin.session_transaction() as sitzung:
        pz = sitzung["csrf"]
    r = admin.post("/bewirtung/foto-vorschau", data={"datei": (io.BytesIO(foto), "a.jpg")},
                   content_type="multipart/form-data", headers={"X-CSRF-Token": pz}, ohne_pruefzeichen=True)
    stand, pruefsumme = r.headers["X-PauschPilot-Stand"], r.headers["X-PauschPilot-Pruefsumme"]
    falsch = [{"pruefsumme": hashlib.sha256(b"anderes Foto").hexdigest(), "stand": stand,          # andere Datei
               "zeilen": ZEILEN["zeilen"]},
              {"pruefsumme": pruefsumme, "stand": "0000000000", "zeilen": ZEILEN["zeilen"]}]      # andere Fassung
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", foto)], **beleg(ocr_vorab=json.dumps(falsch)))
    assert anlagen(app, 1)[0]["text_json"] is None
    for kaputt in ("kein json", "[" * 5000, json.dumps({"x": 1}), json.dumps([{"pruefsumme": 1}]),
                   json.dumps([{"pruefsumme": pruefsumme, "stand": stand, "zeilen": "x"}]),
                   json.dumps([{"pruefsumme": pruefsumme, "stand": 5, "zeilen": []}])):
        r = mit_dateien(admin, "/bewirtung/1", [("a.jpg", foto)], **beleg(ocr_vorab=kaputt))
        assert r.status_code == 302                                           # Beleg trotzdem gespeichert
    assert all(a["text_json"] is None for a in anlagen(app, 1)) and len(anlagen(app, 1)) == 7
    # Unbrauchbare Wörter im sonst passenden Eintrag: Anlage kommt, Text nicht
    schlecht = [{"pruefsumme": pruefsumme, "stand": stand, "zeilen": [{"woerter": [{"t": "x", "b": [0, 0, 1]}]}]}]
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", foto)], **beleg(ocr_vorab=json.dumps(schlecht)))
    assert anlagen(app, 2)[0]["text_json"] is None


def test_nur_pruefen_speichert_nichts(app):
    """Vor dem Hochladen gewählter Dateien fragt das Skript, ob sich alles speichern ließe (nur_pruefen)."""
    admin = admin_einrichten(app)
    r = admin.post("/bewirtung/neu", data=beleg(lokal="", anlass="", nur_pruefen="1"))
    assert r.status_code == 200 and r.get_json()["ok"] is False
    assert any("Lokals" in f for f in r.get_json()["fehler"]) and any("Anlass" in f for f in r.get_json()["fehler"])
    r = admin.post("/bewirtung/neu", data=beleg(trinkgeld="5,00", trinkgeld_nachweis="", nur_pruefen="1"))
    assert r.get_json()["ok"] is False and any("Trinkgeld" in f for f in r.get_json()["fehler"])
    r = admin.post("/bewirtung/neu", data=beleg(nur_pruefen="1"))
    assert r.get_json() == {"ok": True, "fehler": []}
    assert admin.get("/bewirtung").status_code == 200 and db(app).execute("SELECT COUNT(*) FROM bewirtungen").fetchone()[0] == 0
    anlegen(admin)
    r = admin.post("/bewirtung/1", data=beleg(lokal="Neu", nur_pruefen="1"))
    assert r.get_json()["ok"] is True
    assert db(app).execute("SELECT lokal FROM bewirtungen WHERE id = 1").fetchone()[0] == "Restaurant Zur Post"
    # Enter in einem Feld drückt den ersten Absendeknopf: der unsichtbare „Beleg speichern“, nicht „Entfernen“
    mit_dateien(admin, "/bewirtung/1", [("b.pdf", pdf_datei(1))], **beleg())
    html = admin.get("/bewirtung/1").get_data(as_text=True)
    assert html.index('<button type="submit" class="unsichtbar" tabindex="-1" aria-hidden="true">Beleg speichern') \
        < html.index("formaction=")


def test_raender_korrigieren_vor_dem_speichern(app):
    """Im Fenster korrigierte Ränder (und Drehung) eines noch nicht gespeicherten Fotos: Die Vorschau nutzt sie, und
    beim Speichern bekommt die neue Anlage genau diese Ränder – samt erkanntem Text."""
    admin = admin_einrichten(app)
    foto = beleg_foto()
    with admin.session_transaction() as sitzung:
        pz = sitzung["csrf"]
    def vorschau(**felder):
        return admin.post("/bewirtung/foto-vorschau", data=dict(felder, datei=(io.BytesIO(foto), "a.jpg")),
                          content_type="multipart/form-data", headers={"X-CSRF-Token": pz}, ohne_pruefzeichen=True)
    auto = vorschau()
    assert auto.headers["X-PauschPilot-Drehung"] == "0" and len(json.loads(auto.headers["X-PauschPilot-Ecken"])) == 4
    ecken = [[0.1, 0.05], [0.9, 0.05], [0.9, 0.95], [0.1, 0.95]]
    r = vorschau(ecken=json.dumps(ecken), drehung="90")
    assert r.status_code == 200 and json.loads(r.headers["X-PauschPilot-Ecken"]) == ecken
    assert r.headers["X-PauschPilot-Drehung"] == "90" and r.headers["X-PauschPilot-Erkannt"] == "1"
    assert r.headers["X-PauschPilot-Stand"] != auto.headers["X-PauschPilot-Stand"]
    assert vorschau(ecken="kaputt").headers["X-PauschPilot-Stand"] == auto.headers["X-PauschPilot-Stand"]
    assert vorschau(ecken=json.dumps([[0, 0], [0.001, 0], [0.001, 0.001], [0, 0.001]])).status_code == 400  # zu klein
    eintrag = {"pruefsumme": r.headers["X-PauschPilot-Pruefsumme"], "stand": r.headers["X-PauschPilot-Stand"],
               "zeilen": ZEILEN["zeilen"], "ecken": ecken, "drehung": 90}
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", foto)], **beleg(ocr_vorab=json.dumps([eintrag])))
    a = anlagen(app, 1)[0]
    assert json.loads(a["ecken_json"]) == ecken and a["drehung"] == 90 and a["erkannt"] == 1
    text = admin.get(f"/bewirtung/1/anlage/{a['id']}/text").get_json()
    assert text["stand"] == eintrag["stand"] and len(text["zeilen"]) == 2
    # Nur Ränder korrigiert, noch kein Text: Ränder kommen trotzdem mit
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", foto)],
                **beleg(ocr_vorab=json.dumps([dict(eintrag, zeilen=None, drehung=0)])))
    b = anlagen(app, 2)[0]
    assert json.loads(b["ecken_json"]) == ecken and b["drehung"] == 0 and b["text_json"] is None


def test_raender_einer_gespeicherten_anlage_im_fenster(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    mit_dateien(erika, "/bewirtung/neu", [("a.jpg", beleg_foto())], **beleg())
    a = anlagen(app, 1)[0]
    pfad = f"/bewirtung/1/anlage/{a['id']}/ecken"
    textpfad = f"/bewirtung/1/anlage/{a['id']}/text"
    alter_stand = stand_von(erika, textpfad)
    senden(erika, textpfad, dict(ZEILEN, stand=alter_stand))
    # Nur erkennen: ändert nichts
    r = senden(erika, pfad, {"nur_erkennen": True})
    assert r.status_code == 200 and len(r.get_json()["ecken"]) == 4 and "stand" not in r.get_json()
    assert anlagen(app, 1)[0]["ecken_json"] == a["ecken_json"] and anlagen(app, 1)[0]["text_json"] is not None
    # Speichern: neue Ränder und Drehung, neuer Stand, alter Text fällt weg
    ecken = [[0.12, 0.1], [0.88, 0.1], [0.88, 0.9], [0.12, 0.9]]
    r = senden(erika, pfad, {"ecken": ecken, "drehung": 270})
    d = r.get_json()
    assert r.status_code == 200 and d["ecken"] == ecken and d["drehung"] == 270 and d["stand"] != alter_stand
    assert d["bild"] == f"/bewirtung/1/anlage/{a['id']}/bild?v={d['stand']}"
    neu = anlagen(app, 1)[0]
    assert json.loads(neu["ecken_json"]) == ecken and neu["drehung"] == 270 and neu["text_json"] is None
    assert erika.get(textpfad).get_json()["stand"] == d["stand"]
    for falsch in ({"ecken": "x"}, {"ecken": ecken, "drehung": 45}, {"ecken": ecken, "drehung": True}, [], "[" * 3000):
        r = erika.post(pfad, data=falsch if isinstance(falsch, str) else json.dumps(falsch),
                       content_type="application/json", headers={"X-CSRF-Token": stand_csrf(erika)}, ohne_pruefzeichen=True)
        assert r.status_code == 400, falsch
    # Unternehmer am fremden Entwurf, ohne Prüfzeichen, festgeschrieben: abgelehnt
    assert senden(admin, pfad, {"ecken": ecken}).status_code == 403
    assert senden(erika, pfad, {"ecken": ecken}, pruefzeichen=False).status_code == 400
    erika.post("/bewirtung/1/festschreiben", data={})
    assert senden(erika, pfad, {"ecken": ecken}).status_code == 403


def stand_csrf(client) -> str:
    with client.session_transaction() as sitzung:
        return sitzung["csrf"]


def test_original_herunterladen_und_ablage(app):
    admin = admin_einrichten(app)
    foto = beleg_foto()
    html = admin.get("/bewirtung/neu").get_data(as_text=True)
    assert "ablage-hinweis" in html and "hierher ziehen" in html
    mit_dateien(admin, "/bewirtung/neu", [("Kassenbon Ratskeller.jpg", foto), ("r.pdf", pdf_datei(1))], **beleg())
    foto_a, pdf_a = anlagen(app, 1)
    html = admin.get("/bewirtung/1").get_data(as_text=True)
    assert f'data-ocr-ecken-url="/bewirtung/1/anlage/{foto_a["id"]}/ecken"' in html and "data-ocr-ansicht=" in html
    admin.post("/bewirtung/1/festschreiben", data={})                       # Unternehmer: festgeschrieben = freigegeben
    html = admin.get("/bewirtung/1").get_data(as_text=True)
    assert html.count("Original herunterladen") == 2 and "ablage-hinweis" not in html
    nr = db(app).execute("SELECT nr FROM bewirtungen WHERE id = 1").fetchone()[0]
    r = admin.get(f"/bewirtung/1/anlage/{foto_a['id']}/original?herunterladen=1")
    assert r.status_code == 200 and r.data == foto
    assert r.headers["Content-Disposition"].startswith("attachment")
    assert f"{nr}_Rechnung_Kassenbon_Ratskeller.jpg" in r.headers["Content-Disposition"]
    r = admin.get(f"/bewirtung/1/anlage/{pdf_a['id']}/original?herunterladen=1")
    assert r.data[:4] == b"%PDF" and ".pdf" in r.headers["Content-Disposition"]
    assert not admin.get(f"/bewirtung/1/anlage/{foto_a['id']}/original").headers.get(
        "Content-Disposition", "inline").startswith("attachment")                # ohne Parameter wie bisher


def test_unsinnige_ecken_werden_abgefangen(app):
    from rk import belegbild
    assert belegbild.ecken_pruefen([[10 ** 400, 0], [1, 0], [1, 1], [0, 1]]) is None
    admin = admin_einrichten(app)
    foto = beleg_foto()
    with admin.session_transaction() as sitzung:
        pz = sitzung["csrf"]
    r = admin.post("/bewirtung/foto-vorschau", data={"datei": (io.BytesIO(foto), "a.jpg")},
                   content_type="multipart/form-data", headers={"X-CSRF-Token": pz}, ohne_pruefzeichen=True)
    pruefsumme = r.headers["X-PauschPilot-Pruefsumme"]
    linie = [[0.1, 0.1], [0.2, 0.1], [0.3, 0.1], [0.4, 0.1]]                   # Ecken auf einer Linie: zu klein
    vorab = [{"pruefsumme": pruefsumme, "stand": "x", "zeilen": None, "ecken": linie, "drehung": 0}]
    r = mit_dateien(admin, "/bewirtung/neu", [("a.jpg", foto)], **beleg(ocr_vorab=json.dumps(vorab)))
    assert r.status_code == 302
    a = anlagen(app, 1)[0]
    assert json.loads(a["ecken_json"]) != linie                                 # Anlage da, mit erkannten Ecken
    assert senden(admin, f"/bewirtung/1/anlage/{a['id']}/ecken",
                  {"ecken": [[10 ** 400, 0], [1, 0], [1, 1], [0, 1]]}).status_code == 400


def test_drehen_knoepfe_mit_piktogramm(app):
    admin = admin_einrichten(app)
    html = admin.get("/bewirtung/neu").get_data(as_text=True)
    assert 'class="ecken-werkzeuge"' in html and "ecken-abschluss" in html
    assert html.count('class="knopf-symbol"') == 2                           # Links und Rechts drehen im Fenster
    assert 'transform="matrix(-1 0 0 1 20 0)"' in html                       # Rechts = gespiegelt
    mit_dateien(admin, "/bewirtung/neu", [("a.jpg", beleg_foto())], **beleg())
    a = anlagen(app, 1)[0]
    html = admin.get(f"/bewirtung/1/anlage/{a['id']}").get_data(as_text=True)
    assert html.count('class="knopf-symbol"') == 2                           # auch auf der Seite „Ecken prüfen“


def test_eieruhr_waehrend_der_erkennung(app):
    admin = admin_einrichten(app)
    html = admin.get("/bewirtung/neu").get_data(as_text=True)
    assert 'class="ocr-bild ohne-bild" data-ocr-rahmen' in html          # kein kaputtes Bildsymbol vor dem Laden
    assert "data-ocr-warten" in html and 'class="eieruhr"' in html and "data-ocr-warten-text" in html
    js = (Path(__file__).resolve().parent.parent / "rk" / "static" / "belegtext.js").read_text(encoding="utf-8")
    assert js.count("warte(true)") >= 2 and js.count("warte(false)") >= 3
    css = (Path(__file__).resolve().parent.parent / "rk" / "static" / "style.css").read_text(encoding="utf-8")
    assert "@keyframes eieruhr-drehen" in css and ".ocr-bild.ohne-bild img { display: none; }" in css
