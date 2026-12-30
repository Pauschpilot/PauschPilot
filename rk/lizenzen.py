"""Angaben für die Seite „Über PauschPilot“: verwendete Fremdsoftware und deren Lizenzen.

Die Lizenztexte werden bevorzugt aus den tatsächlich installierten Paketen gelesen (passen dann
immer zur installierten Version). Fehlen sie dort, gilt die mitgelieferte Kopie in rk/daten/lizenzen.
"""
import sys
from importlib import metadata
from pathlib import Path

ORDNER = Path(__file__).parent / "daten" / "lizenzen"
WURZEL = Path(__file__).resolve().parent.parent

# paket = Name auf PyPI; dateien = (Merkmal im installierten Paket, mitgelieferte Kopie, Überschrift)
KOMPONENTEN = [
    {"paket": "Flask", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "Web-Anwendung",
     "url": "https://palletsprojects.com/projects/flask/", "dateien": [("license", "flask.txt", None)]},
    {"paket": "Werkzeug", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "Web-Grundlagen, Passwort-Hashes",
     "url": "https://palletsprojects.com/projects/werkzeug/",
     "dateien": [("dist-info", "werkzeug.txt", None),
                 ("icon_license", "werkzeug-icons.txt", "Symbole im Debugger (Silk Icons, CC BY 2.5/3.0)")]},
    {"paket": "Jinja2", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "Seitenvorlagen",
     "url": "https://palletsprojects.com/projects/jinja/", "dateien": [("license", "jinja2.txt", None)]},
    {"paket": "MarkupSafe", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "sichere Textausgabe",
     "url": "https://palletsprojects.com/projects/markupsafe/", "dateien": [("license", "markupsafe.txt", None)]},
    {"paket": "itsdangerous", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "signierte Sitzungen",
     "url": "https://palletsprojects.com/projects/itsdangerous/", "dateien": [("license", "itsdangerous.txt", None)]},
    {"paket": "click", "lizenz": "BSD-3-Clause", "rechte": "Pallets", "zweck": "Abhängigkeit von Flask",
     "url": "https://palletsprojects.com/projects/click/", "dateien": [("license", "click.txt", None)]},
    {"paket": "blinker", "lizenz": "MIT", "rechte": "Jason Kirtland", "zweck": "Abhängigkeit von Flask",
     "url": "https://github.com/pallets-eco/blinker", "dateien": [("license", "blinker.txt", None)]},
    {"paket": "waitress", "lizenz": "ZPL-2.1", "rechte": "Zope Foundation and Contributors", "zweck": "Webserver",
     "url": "https://github.com/Pylons/waitress", "dateien": [("license", "waitress.txt", None)]},
    {"paket": "reportlab", "lizenz": "BSD-3-Clause", "rechte": "ReportLab Inc.", "zweck": "PDF-Abrechnung",
     "url": "https://www.reportlab.com/opensource/",
     "dateien": [("dist-info", "reportlab.txt", None),
                 ("bitstream-vera-license", "reportlab-schriften-bitstream-vera.txt",
                  "Mitgelieferte Schriften Bitstream Vera (von PauschPilot nicht verwendet)"),
                 ("darkgarden-copying.txt", "reportlab-schriften-darkgarden.txt",
                  "Mitgelieferte Schrift DarkGarden (von PauschPilot nicht verwendet)"),
                 ("darkgarden-copying-gpl", "reportlab-schriften-darkgarden-gpl.txt",
                  "GNU General Public License zur Schrift DarkGarden")]},
    {"paket": "pillow", "lizenz": "MIT-CMU", "rechte": "Jeffrey A. Clark und Mitwirkende", "zweck": "Logos im PDF",
     "url": "https://python-pillow.github.io/", "dateien": [("license", "pillow.txt", None)]},
    {"paket": "charset-normalizer", "lizenz": "MIT", "rechte": "TAHRI Ahmed R.", "zweck": "Abhängigkeit von ReportLab",
     "url": "https://github.com/jawah/charset_normalizer", "dateien": [("license", "charset-normalizer.txt", None)]},
    {"paket": "pypdf", "lizenz": "BSD-3-Clause", "rechte": "Mathieu Fenniak und Mitwirkende",
     "zweck": "Storniert-Stempel im PDF",
     "url": "https://github.com/py-pdf/pypdf", "dateien": [("license", "pypdf.txt", None)]},
    # Texterkennung für Bewirtungsbelege (ab 2.1): läuft im Browser, Dateien liegen in rk/static/ocr (kein PyPI-Paket,
    # deshalb mit fester Version). Holen und aktualisieren: werkzeuge/ocr_holen.py – dort die Version mit ändern.
    {"paket": "Tesseract.js", "version": "7.0.0", "lizenz": "Apache-2.0",
     "rechte": "Kevin Kwok, Guillermo Webster, Jerome Wu, Balearica und Mitwirkende",
     "zweck": "Texterkennung auf Belegfotos (im Browser)", "url": "https://github.com/naptha/tesseract.js",
     "dateien": [("-", "tesseract-js.txt", None),
                 ("-", "tesseract-js-enthalten.txt", "In Tesseract.js enthalten (MIT, BSD-3-Clause, Apache-2.0)")]},
    {"paket": "Tesseract (tesseract.js-core)", "version": "7.0.0", "lizenz": "Apache-2.0",
     "rechte": "Google, Tesseract-Mitwirkende", "zweck": "Rechenkern der Texterkennung",
     "url": "https://github.com/tesseract-ocr/tesseract",
     "dateien": [("-", "tesseract.txt", "Lizenz Tesseract"),
                 ("-", "tesseract-bibliotheken.txt",
                  "Im Rechenkern enthalten: Leptonica, libjpeg, giflib, libpng, LibTIFF, libwebp, zlib, OpenLibm, Emscripten, musl")]},
    {"paket": "Tesseract-Sprachdaten Deutsch und Englisch", "version": "4.0.0_best_int", "lizenz": "Apache-2.0",
     "rechte": "Google", "zweck": "Schriftmodelle der Texterkennung", "url": "https://github.com/tesseract-ocr/tessdata_best",
     "dateien": [("-", "tessdata.txt", None)]},
    # PDF-Anzeige in der App auf dem Home-Bildschirm (ab 2.1): läuft im Browser, Dateien liegen in rk/static/pdfjs
    # (kein PyPI-Paket, deshalb mit fester Version). Holen und aktualisieren: werkzeuge/pdfjs_holen.py.
    {"paket": "pdf.js (pdfjs-dist)", "version": "6.5.438", "lizenz": "Apache-2.0",
     "rechte": "Mozilla Foundation und Mitwirkende", "zweck": "PDF-Anzeige in der App auf dem Home-Bildschirm (im Browser)",
     "url": "https://github.com/mozilla/pdf.js",
     "dateien": [("-", "pdfjs.txt", None),
                 ("-", "pdfjs-enthalten.txt",
                  "In pdf.js enthalten: Ersatzschriften Foxit (BSD-3-Clause), OpenJPEG (BSD-2-Clause), "
                  "JBIG2 aus PDFium (BSD-3-Clause), qcms (MIT), Farbprofil CGATS001Compat (CC0), core-js (MIT)")]},
]

# Nur in der Windows-App (Setup, windows/requirements-app.txt): das eigene Fenster. Erscheinen nur dort unter
# „Über PauschPilot“. Microsoft.Web.WebView2 ist kein Python-Paket – die Dateien liegen in pywebview.
KOMPONENTEN_APP = [
    {"paket": "pywebview", "lizenz": "BSD-3-Clause", "rechte": "Roman Sirokov und Mitwirkende",
     "zweck": "eigenes Fenster der Windows-App", "url": "https://pywebview.flowrl.com/",
     "dateien": [("license", "pywebview.txt", None)]},
    {"paket": "Microsoft.Web.WebView2", "lizenz": "BSD-3-Clause", "rechte": "Microsoft Corporation",
     "zweck": "Anbindung an WebView2 (in pywebview enthalten)",
     "url": "https://learn.microsoft.com/microsoft-edge/webview2/", "dateien": [("-", "webview2.txt", None)]},
    {"paket": "pythonnet", "lizenz": "MIT", "rechte": "Python.NET-Projekt", "zweck": "Abhängigkeit von pywebview",
     "url": "https://pythonnet.github.io/", "dateien": [("license", "pythonnet.txt", None)]},
    {"paket": "clr_loader", "lizenz": "MIT", "rechte": "Benedikt Reinartz", "zweck": "Abhängigkeit von pythonnet",
     "url": "https://github.com/pythonnet/clr-loader", "dateien": [("license", "clr-loader.txt", None)]},
    {"paket": "cffi", "lizenz": "MIT-0", "rechte": "Armin Rigo, Maciej Fijalkowski und Mitwirkende",
     "zweck": "Abhängigkeit von clr_loader", "url": "https://cffi.readthedocs.io/",
     "dateien": [("license", "cffi.txt", None)]},
    {"paket": "pycparser", "lizenz": "BSD-3-Clause", "rechte": "Eli Bendersky", "zweck": "Abhängigkeit von cffi",
     "url": "https://github.com/eliben/pycparser", "dateien": [("license", "pycparser.txt", None)]},
    {"paket": "bottle", "lizenz": "MIT", "rechte": "Marcel Hellkamp", "zweck": "Abhängigkeit von pywebview",
     "url": "https://bottlepy.org/", "dateien": [("license", "bottle.txt", None)]},
    {"paket": "proxy_tools", "lizenz": "BSD-2-Clause", "rechte": "Armin Ronacher, Jonathan Tushman",
     "zweck": "Abhängigkeit von pywebview", "url": "https://github.com/jtushman/proxy_tools",
     "dateien": [("license", "proxy-tools.txt", None)]},
    {"paket": "typing_extensions", "lizenz": "PSF-2.0", "rechte": "Python Software Foundation",
     "zweck": "Abhängigkeit von pywebview", "url": "https://github.com/python/typing_extensions",
     "dateien": [("license", "typing-extensions.txt", None)]},
]


def _version(paket: str) -> str | None:
    try:
        return metadata.version(paket)
    except metadata.PackageNotFoundError:
        return None


def _aus_paket(paket: str, merkmal: str) -> str | None:
    """Lizenzdatei aus dem installierten Paket lesen; merkmal = Teil des Dateipfads (klein geschrieben)."""
    try:
        dist = metadata.distribution(paket)
    except metadata.PackageNotFoundError:
        return None
    for datei in dist.files or []:
        pfad = str(datei).lower()
        name = pfad.rsplit("/", 1)[-1]
        if merkmal == "license":
            passt = ".dist-info/" in pfad and ("licen" in name or "copying" in name)
        elif merkmal == "dist-info":
            passt = ".dist-info/" in pfad and "licen" in name
        else:
            passt = merkmal in name
        if passt:
            try:
                return datei.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    return None


def _kopie(name: str) -> str:
    try:
        return (ORDNER / name).read_text(encoding="utf-8")
    except OSError:
        return ""


def komponenten(app: bool = False) -> list[dict]:
    """Fremdsoftware mit Version und Lizenztexten; app: dazu die Pakete der Windows-App."""
    liste = []
    for k in KOMPONENTEN + (KOMPONENTEN_APP if app else []):
        texte = []
        for merkmal, kopie, titel in k["dateien"]:
            text = _aus_paket(k["paket"], merkmal) or _kopie(kopie)
            if text:
                texte.append({"titel": titel or f"Lizenz {k['paket']}", "text": text.strip()})
        liste.append(dict(k, version=k.get("version") or _version(k["paket"]), texte=texte))
    return liste


def laufzeit() -> dict:
    """Python selbst (läuft im Container, wird von PauschPilot nicht mitgeliefert)."""
    version = ".".join(str(x) for x in sys.version_info[:3])
    text = ""
    for kandidat in (Path(sys.base_prefix) / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "LICENSE.txt",
                     ORDNER / "python.txt"):
        try:
            text = kandidat.read_text(encoding="utf-8")
            break
        except OSError:
            continue
    return {"python": version, "python_text": text.strip()}


def eigene_lizenz() -> dict | None:
    """Lizenz von PauschPilot selbst (Datei LICENSE im Projekt)."""
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "LIZENZ.md"):
        pfad = WURZEL / name
        if pfad.is_file():
            text = pfad.read_text(encoding="utf-8").strip()
            zeilen = [z.strip() for z in text.splitlines() if z.strip()]
            # Titel = erste Überschrift; davor stehen die Zeilen „Required Notice:“ und „Licensor Line of Business:“
            erste = next((z.strip("# ").strip() for z in zeilen if z.startswith("#")), zeilen[0] if zeilen else "Lizenz")
            return {"titel": erste, "text": text}
    return None
