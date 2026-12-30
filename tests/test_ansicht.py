"""Ansicht für PDFs, Fotos und Downloads in der App auf dem Home-Bildschirm (/ansicht, rk/static/ansicht.js)."""
import importlib.util
import re
from pathlib import Path

from rk import lizenzen
from test_app import admin_einrichten

WURZEL = Path(__file__).resolve().parent.parent
PDFJS = WURZEL / "rk" / "static" / "pdfjs"


def _werkzeug():
    spec = importlib.util.spec_from_file_location("pdfjs_holen", WURZEL / "werkzeuge" / "pdfjs_holen.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def test_ansicht_seite(app):
    admin = admin_einrichten(app)
    r = admin.get("/ansicht?quelle=/abrechnung/1/pdf&zurueck=/abrechnung")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'data-quelle="/abrechnung/1/pdf"' in html and 'href="/abrechnung" data-ansicht-zurueck' in html
    assert re.search(r'data-pdfjs="/static/pdfjs/pdf\.min\.mjs\?v=[^"]+"', html)
    assert 'type="module" src="/static/ansicht.js?v=' in html and 'class="eieruhr"' in html
    assert "'wasm-unsafe-eval'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"
    # ohne gültiges „zurueck“: zur Übersicht
    html = admin.get("/ansicht?quelle=/x.pdf&zurueck=https://fremd.example/").get_data(as_text=True)
    assert 'href="/" data-ansicht-zurueck' in html


def test_ansicht_nur_fuer_eigene_adressen(app):
    admin = admin_einrichten(app)
    for quelle in ("", "abrechnung/1/pdf", "https://fremd.example/a.pdf", "//fremd.example/a.pdf", "/\\fremd.example",
                   "javascript:alert(1)", "/a\nb", "/ansicht?quelle=/x", "/ansicht/", "/x:y"):
        assert admin.get("/ansicht", query_string={"quelle": quelle}).status_code == 404, quelle
    assert admin.get("/ansicht", query_string={"quelle": "/abrechnung/vorschau?von=2026-03-01&bis=2026-03-31"}).status_code == 200


def test_ansicht_nur_angemeldet(app):
    r = app.test_client().get("/ansicht?quelle=/abrechnung/1/pdf")
    assert r.status_code == 302 and "/anmelden" in r.headers["Location"]


def test_app_leitet_nur_auf_dem_home_bildschirm_um(app):
    admin = admin_einrichten(app)
    assert 'data-ansicht-url="/ansicht"' in admin.get("/").get_data(as_text=True)
    assert "data-ansicht-url" not in app.test_client().get("/anmelden").get_data(as_text=True)
    js = (WURZEL / "rk" / "static" / "app.js").read_text(encoding="utf-8")
    assert "const app = window.navigator.standalone === true;" in js   # nur iPhone/iPad, nicht Android oder PC
    assert 'getAttribute("data-ansicht-url")' in js and "window.PP.verlassenOk(null)" in js
    assert 'meta[name="csrf-token"]' in js           # Prüfzeichen nicht in die Adresse der Vorschau


def test_pdfjs_dateien_version_und_lizenzen(app):
    w = _werkzeug()
    for datei in ("pdf.min.mjs", "pdf.worker.min.mjs", "standard_fonts/FoxitSerif.pfb", "standard_fonts/FoxitSymbol.pfb", "wasm/openjpeg.wasm", "wasm/jbig2.wasm", "wasm/qcms_bg.wasm",
                  "iccs/CGATS001Compat-v2-micro.icc"):
        assert (PDFJS / datei).is_file(), datei
    for datei in ("pdf.min.mjs", "pdf.worker.min.mjs"):           # Programm und Worker aus derselben Version
        assert w.VERSION in (PDFJS / datei).read_text(encoding="utf-8"), datei
    eintrag = next(k for k in lizenzen.KOMPONENTEN if k["paket"].startswith("pdf.js"))
    assert eintrag["version"] == w.VERSION and eintrag["lizenz"] == "Apache-2.0"
    texte = WURZEL / "rk" / "daten" / "lizenzen"
    assert "Apache License" in (texte / "pdfjs.txt").read_text(encoding="utf-8")
    enthalten = (texte / "pdfjs-enthalten.txt").read_text(encoding="utf-8")
    assert "OpenJPEG" in enthalten and "qcms" in enthalten and "core-js" in enthalten and "PDFium" in enthalten
    # Liberation Sans steht unter GPL-2.0 (mit Ausnahmen) – bewusst nicht dabei, iOS hat Helvetica selbst
    assert not list(PDFJS.glob("standard_fonts/Liberation*")) and "Liberation" not in enthalten
    # Module brauchen den richtigen Dateityp, sonst lädt der Browser sie nicht
    c = app.test_client()
    assert c.get("/static/pdfjs/pdf.min.mjs").mimetype == "text/javascript"
    assert c.get("/static/pdfjs/wasm/openjpeg.wasm").mimetype == "application/wasm"
