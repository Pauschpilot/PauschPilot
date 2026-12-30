"""Texterkennung für Bewirtungsbelege holen oder aktualisieren: rk/static/ocr/

PauschPilot erkennt den Text auf Rechnungsfotos im Browser mit Tesseract.js (Apache-2.0). Die Dateien liegen in der
App selbst, damit kein fremder Server gebraucht wird. Dieses Werkzeug lädt die unten genannten Versionen aus dem
npm-Verzeichnis, prüft deren Prüfsummen und legt nur die benötigten Dateien ab:

* tesseract.min.js und worker.min.js (Tesseract.js),
* der Rechenkern in drei Fassungen (nur LSTM; der Browser wählt die schnellste, die er kann),
* die Sprachdaten Deutsch und Englisch („4.0.0_best_int“, kleinste Fassung für LSTM).

Aufruf:  python werkzeuge/ocr_holen.py

Neue Version: VERSIONEN und PRUEFSUMMEN anpassen (Werte mit „npm view <paket>@<version> dist.integrity“),
Werkzeug laufen lassen, Tests laufen lassen, im Browser einen Beleg erkennen lassen. Die Versionen stehen zusätzlich
in rk/lizenzen.py (Tesseract.js, Rechenkern) und in rk/belegtext.py (SPRACHDATEN – nur so holen die Browser neue
Sprachdaten); tests/test_belegtext.py prüft, dass alles zusammenpasst. Ändern sich Lizenzen, auch rk/lizenzen.py und
rk/daten/lizenzen/ pflegen.
"""
import base64
import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
ZIEL = WURZEL / "rk" / "static" / "ocr"

VERSIONEN = {"tesseract.js": "7.0.0", "tesseract.js-core": "7.0.0", "@tesseract.js-data/deu": "1.0.0",
             "@tesseract.js-data/eng": "1.0.0"}
PRUEFSUMMEN = {
    "tesseract.js": "sha512-exPBkd+z+wM1BuMkx/Bjv43OeLBxhL5kKWsz/9JY+DXcXdiBjiAch0V49QR3oAJqCaL5qURE0vx9Eo+G5YE7mA==",
    "tesseract.js-core": "sha512-WnNH518NzmbSq9zgTPeoF8c+xmilS8rFIl1YKbk/ptuuc7p6cLNELNuPAzcmsYw450ca6bLa8j3t0VAtq435Vw==",
    "@tesseract.js-data/deu": "sha512-3ter1p2gFAiCd5CMC+PodZ9YY2UDomkKj+ytlKeeZqOUmhLx1SDnYPf5zog0g5MBbxYveW+8omI3PUflqHfZ4Q==",
    "@tesseract.js-data/eng": "sha512-mbTumm6KQPUHyzTPQaF3ObXYnx0SqqfV2nabqFVQBwD6Kl7PhGSLSzOlfFTWy0P3BjghaSKA2W9GB19Jk+ZcTg==",
}
# Paket → {Datei im Paket: Ziel unter rk/static/ocr}
DATEIEN = {
    "tesseract.js": {"package/dist/tesseract.min.js": "tesseract.min.js", "package/dist/worker.min.js": "worker.min.js"},
    "tesseract.js-core": {f"package/tesseract-core{v}-lstm.wasm.js": f"kern/tesseract-core{v}-lstm.wasm.js"
                          for v in ("", "-simd", "-relaxedsimd")},
    "@tesseract.js-data/deu": {"package/4.0.0_best_int/deu.traineddata.gz": "sprachen/deu.traineddata.gz"},
    "@tesseract.js-data/eng": {"package/4.0.0_best_int/eng.traineddata.gz": "sprachen/eng.traineddata.gz"},
}


def _laden(paket: str, version: str) -> bytes:
    name = paket.rsplit("/", 1)[-1]
    url = f"https://registry.npmjs.org/{paket}/-/{name}-{version}.tgz"
    with urllib.request.urlopen(url, timeout=120) as antwort:
        return antwort.read()


def _pruefen(paket: str, daten: bytes) -> None:
    art, erwartet = PRUEFSUMMEN[paket].split("-", 1)
    ist = base64.b64encode(hashlib.new(art, daten).digest()).decode()
    if ist != erwartet:
        sys.exit(f"Prüfsumme von {paket} stimmt nicht – abgebrochen, nichts geändert.")


def main() -> None:
    inhalte = {}
    for paket, version in VERSIONEN.items():
        print(f"Lade {paket} {version} …")
        daten = _laden(paket, version)
        _pruefen(paket, daten)
        with tarfile.open(fileobj=io.BytesIO(daten), mode="r:gz") as tar:
            for quelle, ziel in DATEIEN[paket].items():
                datei = tar.extractfile(quelle)
                if datei is None:
                    sys.exit(f"{quelle} fehlt in {paket} {version} – abgebrochen, nichts geändert.")
                inhalte[ziel] = datei.read()
    for ziel, inhalt in inhalte.items():
        pfad = ZIEL / ziel
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_bytes(inhalt)
        print(f"  {pfad.relative_to(WURZEL)}  {len(inhalt) / 1e6:.1f} MB")
    print("Fertig. Jetzt die Tests laufen lassen und einen Beleg im Browser erkennen lassen.")


if __name__ == "__main__":
    main()
