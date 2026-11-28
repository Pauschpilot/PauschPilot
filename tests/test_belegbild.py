"""Fotos von Rechnungen: Formate prüfen, Ränder erkennen, gerade ziehen und lesbar machen (rk/belegbild.py)."""
import io

import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

from rk import belegbild as bb

ECKEN = ((420, 180), (1180, 260), (1100, 1450), (330, 1380))


def beleg_foto(hintergrund=(70, 55, 45), ecken=ECKEN, groesse=(1600, 1600), schatten=True, art="JPEG", exif=None) -> bytes:
    """Heller Beleg mit Textzeilen, schräg fotografiert auf einem Tisch, mit Schatten."""
    bild = Image.new("RGB", groesse, hintergrund)
    zeichnen = ImageDraw.Draw(bild)
    zeichnen.polygon(ecken, fill=(238, 236, 228))
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = ecken
    for k in range(1, 18):
        t = k / 19
        lx, ly = x0 + (x3 - x0) * t, y0 + (y3 - y0) * t
        rx, ry = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
        zeichnen.line([(lx + (rx - lx) * 0.1, ly + (ry - ly) * 0.1), (lx + (rx - lx) * 0.75, ly + (ry - ly) * 0.75)],
                      fill=(40, 40, 40), width=6)
    if schatten:
        maske = Image.new("L", groesse, 0)
        ImageDraw.Draw(maske).ellipse((700, 700, 1400, 1500), fill=60)
        bild = Image.composite(Image.new("RGB", groesse, (0, 0, 0)), bild, maske)
    puffer = io.BytesIO()
    if exif is not None:
        bild.save(puffer, art, exif=exif)
    else:
        bild.save(puffer, art)
    return puffer.getvalue()


def pdf_datei(seiten=2) -> bytes:
    puffer = io.BytesIO()
    c = canvas.Canvas(puffer)
    for i in range(seiten):
        c.drawString(100, 700, f"Rechnung Seite {i + 1}")
        c.showPage()
    c.save()
    return puffer.getvalue()


def test_erkennt_beleg_auf_dunklem_tisch():
    bild = bb.laden(beleg_foto())
    ecken, sicher = bb.ecken_erkennen(bild)
    assert sicher
    for (x, y), (sx, sy) in zip(ecken, ECKEN):
        assert abs(x * 1600 - sx) < 0.03 * 1600 and abs(y * 1600 - sy) < 0.03 * 1600


def test_unsicher_heisst_ganzes_bild():
    bild = bb.laden(beleg_foto(hintergrund=(240, 240, 238), schatten=False))
    assert bb.ecken_erkennen(bild) == (bb.GANZ, False)
    leer = Image.new("RGB", (800, 600), (30, 30, 30))
    assert bb.ecken_erkennen(leer) == (bb.GANZ, False)


def test_aufbereiten_zieht_gerade_und_macht_hell():
    bild = bb.laden(beleg_foto())
    ecken, _ = bb.ecken_erkennen(bild)
    ergebnis = Image.open(io.BytesIO(bb.aufbereiten(bild, ecken)))
    assert ergebnis.format == "JPEG" and ergebnis.mode == "L"
    assert 1.4 < ergebnis.height / ergebnis.width < 1.8                  # hochkant wie der Beleg
    assert max(ergebnis.size) <= bb.ZIEL
    hist = ergebnis.histogram()
    assert sum(hist[200:]) / sum(hist) > 0.7                              # Papier hell, auch im Schatten
    assert sum(hist[:100]) / sum(hist) > 0.01                             # Schrift bleibt dunkel
    gedreht = Image.open(io.BytesIO(bb.aufbereiten(bild, ecken, drehung=90)))
    assert gedreht.size == (ergebnis.height, ergebnis.width)
    farbig = Image.open(io.BytesIO(bb.aufbereiten(bild, ecken, farbe=True)))
    assert farbig.mode == "RGB"
    with pytest.raises(bb.BildFehler, match="zu klein"):
        bb.aufbereiten(bild, [[0.5, 0.5], [0.501, 0.5], [0.501, 0.501], [0.5, 0.501]])


def test_grosses_foto_wird_verkleinert():
    bild = bb.laden(beleg_foto(ecken=((200, 100), (3800, 120), (3780, 5800), (220, 5900)), groesse=(4000, 6000),
                               schatten=False))
    ergebnis = Image.open(io.BytesIO(bb.aufbereiten(bild, bb.ecken_erkennen(bild)[0])))
    assert max(ergebnis.size) == bb.ZIEL
    assert max(Image.open(io.BytesIO(bb.ansicht(bild))).size) == bb.ANSICHT


def test_handyfoto_wird_richtig_herum_gedreht():
    exif = Image.Exif()
    exif[0x0112] = 6  # Kamera hochkant gehalten: um 90° drehen
    bild = bb.laden(beleg_foto(groesse=(1600, 1200), ecken=((200, 100), (1400, 100), (1400, 1100), (200, 1100)),
                               exif=exif.tobytes()))
    assert bild.size == (1200, 1600)


def test_formate_und_fehler():
    assert bb.art(beleg_foto()) == "jpg"
    assert bb.art(beleg_foto(art="PNG")) == "png"
    assert bb.art(pdf_datei()) == "pdf"
    with pytest.raises(bb.BildFehler, match="HEIC"):
        bb.art(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic")
    with pytest.raises(bb.BildFehler, match="Erlaubt sind"):
        bb.art(b"GIF89a....")
    with pytest.raises(bb.BildFehler, match="leer"):
        bb.art(b"")
    with pytest.raises(bb.BildFehler, match="beschädigt"):
        bb.laden(b"\xff\xd8\xff\xe0 kaputt")
    assert bb.pdf_seiten(pdf_datei(3)) == 3
    with pytest.raises(bb.BildFehler, match="beschädigt"):
        bb.pdf_seiten(b"%PDF-1.4 kaputt")
    # Durchsichtiges PNG wird auf Weiß gelegt
    puffer = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(puffer, "PNG")
    assert bb.laden(puffer.getvalue()).getpixel((5, 5)) == (255, 255, 255)


def test_ecken_aus_dem_formular():
    assert bb.ecken_pruefen([[0, 0], [1, 0], [1, 1], [0, 1]]) == bb.GANZ
    for falsch in (None, "x", [[0, 0]] * 3, [[0, 0], [1, 0], [1, 2], [0, 1]], [["a", 0]] * 4):
        assert bb.ecken_pruefen(falsch) is None
