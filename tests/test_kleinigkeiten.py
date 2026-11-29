"""Kleinigkeiten aus dem Review (E): Logo-Pixelgrenze, Warnungen statt stillem Weglassen im PDF, Farbvorschau.

- Ein Logo darf höchstens 16 Megapixel haben – auch eine kleine Datei kann beim Öffnen riesig werden („Bildbombe“).
- Ein älteres, zu großes oder defektes Logo bzw. eine defekte Unterschrift lässt das PDF nicht scheitern, steht aber
  als Warnung im Protokoll des Containers.
- Die Farbvorschau in den Einstellungen sagt, wenn sie nicht erreichbar ist, statt still nichts zu tun.
"""
import logging
from io import BytesIO
from pathlib import Path

from PIL import Image
from werkzeug.datastructures import FileStorage

import rk.pdf
from rk import marke

WURZEL = Path(__file__).resolve().parents[1]


def png(breite, hoehe, modus="1") -> bytes:
    puffer = BytesIO()
    Image.new(modus, (breite, hoehe)).save(puffer, "PNG")
    return puffer.getvalue()


def hochladen(app, daten: bytes, name="logo.png", art="pdf"):
    with app.test_request_context():
        return marke.speichere(art, FileStorage(BytesIO(daten), filename=name)), marke.eigene_datei(art)


def test_normales_logo(app):
    fehler, datei = hochladen(app, png(1200, 400, "RGB"))
    assert fehler is None and datei is not None and datei.name == "pdf.png"


def test_logo_mit_zu_vielen_pixeln(app):
    daten = png(5000, 4000)          # 20 Megapixel, als PNG aber nur wenige Kilobyte
    assert len(daten) < marke.MAX_GROESSE
    fehler, datei = hochladen(app, daten)
    assert fehler == marke.ZU_GROSS and datei is None


def test_bildbombe(app):
    fehler, datei = hochladen(app, png(14000, 14000))   # 196 Megapixel – Pillow selbst schlägt Alarm
    assert fehler == marke.ZU_GROSS and datei is None


def test_kaputtes_logo_bleibt_abgelehnt(app):
    assert hochladen(app, b"\x89PNG kein Bild")[0] == "Die Datei ist kein gültiges Bild."


def test_pdf_ohne_zu_grosses_altes_logo_mit_warnung(tmp_path, caplog):
    alt = tmp_path / "pdf.png"
    alt.write_bytes(png(5000, 4000))  # wie vor der Pixelgrenze hochgeladen
    with caplog.at_level(logging.WARNING, logger="rk.pdf"):
        assert rk.pdf._logo(alt) is None
    assert "PDF ohne Logo" in caplog.text and "5000 × 4000" in caplog.text


def test_pdf_ohne_defektes_logo_mit_warnung(tmp_path, caplog):
    kaputt = tmp_path / "pdf.png"
    kaputt.write_bytes(b"kein Bild")
    with caplog.at_level(logging.WARNING, logger="rk.pdf"):
        assert rk.pdf._logo(kaputt) is None
        assert rk.pdf._unterschrift_bild(b"auch kein Bild", 100) is None
    assert "Logo pdf.png nicht lesbar" in caplog.text and "Unterschrift nicht lesbar" in caplog.text


def test_pdf_warnungen_landen_im_protokoll_der_app():
    """rk.pdf ist ein Unter-Logger von „rk“ (dem Logger der App) – seine Warnungen erscheinen dort mit."""
    assert rk.pdf.log.name == "rk.pdf" and rk.pdf.log.propagate


def test_farbvorschau_meldet_stoerung():
    js = (WURZEL / "rk/static/einstellungen.js").read_text(encoding="utf-8")
    html = (WURZEL / "rk/templates/einstellungen.html").read_text(encoding="utf-8")
    assert 'id="farben-stoerung" hidden' in html
    assert "gestoert(" in js and "catch (e) { return; }" not in js and "if (!antwort.ok) return;" not in js
