"""PDF-Anzeige für die App auf dem Home-Bildschirm holen oder aktualisieren: rk/static/pdfjs/

Auf iPhone und iPad öffnet eine Web-App vom Home-Bildschirm PDFs im eigenen Fenster ohne „Zurück“, und eingebettet
zeigt iOS nur die erste Seite. Deshalb zeigt PauschPilot PDFs dort selbst an (Seite /ansicht) – mit pdf.js von
Mozilla (Apache-2.0). Die Dateien liegen in der App selbst, damit kein fremder Server gebraucht wird. Dieses Werkzeug
lädt die unten genannte Version aus dem npm-Verzeichnis, prüft die Prüfsumme und legt nur die benötigten Dateien ab:

* pdf.min.mjs und pdf.worker.min.mjs aus der Fassung „legacy“ (läuft auch auf älteren iPhones),
* standard_fonts: nur die Foxit-Schriften (Symbol, Dingbats sowie Ersatz für Serifen- und Schreibmaschinenschrift),
* wasm: Bildformate JPEG 2000 und JBIG2 sowie Farbprofile (gescannte Belege), iccs: CMYK-Profil.

Nicht dabei: Liberation Sans (GPL-2.0 mit Ausnahmen – für Helvetica, die Schrift der PDFs von PauschPilot, nimmt
pdf.js die Schrift des Geräts; iPhone und iPad haben Helvetica), cmaps (nur für nicht eingebettete chinesische,
japanische, koreanische Schriften), Skripte in PDFs. Die Lizenztexte schreibt das Werkzeug mit nach
rk/daten/lizenzen/pdfjs.txt und pdfjs-enthalten.txt – dazu core-js (MIT), das in der Fassung „legacy“ steckt.

Aufruf:  python werkzeuge/pdfjs_holen.py

Neue Version: VERSION und PRUEFSUMME anpassen (Werte mit „npm view pdfjs-dist@<version> dist.integrity“), Werkzeug
laufen lassen, Tests laufen lassen, in der Home-Bildschirm-App eine PDF ansehen. Die Version steht zusätzlich in
rk/lizenzen.py; tests/test_ansicht.py prüft, dass alles zusammenpasst.
"""
import base64
import hashlib
import io
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
ZIEL = WURZEL / "rk" / "static" / "pdfjs"
LIZENZEN = WURZEL / "rk" / "daten" / "lizenzen"

PAKET = "pdfjs-dist"
VERSION = "6.5.438"
PRUEFSUMME = "sha512-vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA=="

DATEIEN = {"package/legacy/build/pdf.min.mjs": "pdf.min.mjs",
           "package/legacy/build/pdf.worker.min.mjs": "pdf.worker.min.mjs",
           "package/wasm/openjpeg.wasm": "wasm/openjpeg.wasm",
           "package/wasm/jbig2.wasm": "wasm/jbig2.wasm",
           "package/wasm/qcms_bg.wasm": "wasm/qcms_bg.wasm",
           "package/iccs/CGATS001Compat-v2-micro.icc": "iccs/CGATS001Compat-v2-micro.icc"}
SCHRIFTEN = ("package/standard_fonts/Foxit", (".pfb",))
# Lizenztexte der enthaltenen Teile: (Datei im Paket, Überschrift)
ENTHALTEN = [("package/standard_fonts/LICENSE_FOXIT", "Ersatzschriften Foxit (standard_fonts/Foxit*.pfb), BSD-3-Clause"),
             ("package/wasm/LICENSE_OPENJPEG", "OpenJPEG (wasm/openjpeg.wasm), BSD-2-Clause"),
             ("package/wasm/LICENSE_PDFJS_OPENJPEG", "pdf.js-Anbindung an OpenJPEG"),
             ("package/wasm/LICENSE_JBIG2", "JBIG2-Decoder aus PDFium (wasm/jbig2.wasm), BSD-3-Clause"),
             ("package/wasm/LICENSE_PDFJS_JBIG2", "pdf.js-Anbindung an JBIG2"),
             ("package/wasm/LICENSE_QCMS", "qcms (wasm/qcms_bg.wasm), MIT"),
             ("package/wasm/LICENSE_PDFJS_QCMS", "pdf.js-Anbindung an qcms"),
             ("package/iccs/LICENSE", "Farbprofil CGATS001Compat (iccs/), CC0 1.0")]


MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""


def _core_js(programm: bytes) -> str:
    """core-js (MIT) steckt in der Fassung „legacy“ – Version und Urhebervermerk stehen im Programm selbst."""
    text = programm.decode("utf-8")
    m = re.search(r'version:"([0-9.]+)",mode:[^,]+,copyright:"([^"]+)"', text)
    if not m:
        sys.exit("core-js-Vermerk in pdf.min.mjs nicht gefunden – abgebrochen, nichts geändert.")
    vermerk = m.group(2).replace(" All rights reserved.", "")
    return (f"{'=' * 78}\ncore-js {m.group(1)} (in pdf.min.mjs und pdf.worker.min.mjs), MIT\n{'=' * 78}\n\n"
            f"Copyright (c) {vermerk.lstrip('© ')}\n\n{MIT}\n")


def _laden() -> bytes:
    url = f"https://registry.npmjs.org/{PAKET}/-/{PAKET}-{VERSION}.tgz"
    with urllib.request.urlopen(url, timeout=120) as antwort:
        return antwort.read()


def _pruefen(daten: bytes) -> None:
    art, erwartet = PRUEFSUMME.split("-", 1)
    if base64.b64encode(hashlib.new(art, daten).digest()).decode() != erwartet:
        sys.exit(f"Prüfsumme von {PAKET} stimmt nicht – abgebrochen, nichts geändert.")


def main() -> None:
    print(f"Lade {PAKET} {VERSION} …")
    daten = _laden()
    _pruefen(daten)
    inhalte, lizenz, enthalten = {}, None, []
    with tarfile.open(fileobj=io.BytesIO(daten), mode="r:gz") as tar:
        def lesen(name: str) -> bytes:
            datei = tar.extractfile(name)
            if datei is None:
                sys.exit(f"{name} fehlt in {PAKET} {VERSION} – abgebrochen, nichts geändert.")
            return datei.read()
        for quelle, ziel in DATEIEN.items():
            inhalte[ziel] = lesen(quelle)
        ordner, endungen = SCHRIFTEN
        for name in tar.getnames():
            if name.startswith(ordner) and name.endswith(endungen):
                inhalte["standard_fonts/" + name.rsplit("/", 1)[-1]] = lesen(name)
        lizenz = lesen("package/LICENSE").decode("utf-8")
        for name, titel in ENTHALTEN:
            enthalten.append(f"{'=' * 78}\n{titel}\n{'=' * 78}\n\n{lesen(name).decode('utf-8').strip()}\n")
    if not any(z.startswith("standard_fonts/") for z in inhalte):
        sys.exit("Keine Ersatzschriften im Paket gefunden – abgebrochen, nichts geändert.")
    enthalten.append(_core_js(inhalte["pdf.min.mjs"]))
    for ziel, inhalt in sorted(inhalte.items()):
        pfad = ZIEL / ziel
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_bytes(inhalt)
        print(f"  {pfad.relative_to(WURZEL)}  {len(inhalt) / 1e6:.2f} MB")
    (LIZENZEN / "pdfjs.txt").write_text(lizenz, encoding="utf-8", newline="\n")
    (LIZENZEN / "pdfjs-enthalten.txt").write_text("\n".join(enthalten), encoding="utf-8", newline="\n")
    print(f"  Lizenztexte: rk/daten/lizenzen/pdfjs.txt, pdfjs-enthalten.txt")
    print(f"Zusammen {sum(len(i) for i in inhalte.values()) / 1e6:.1f} MB. "
          "Jetzt die Tests laufen lassen und eine PDF in der Home-Bildschirm-App ansehen.")


if __name__ == "__main__":
    main()
