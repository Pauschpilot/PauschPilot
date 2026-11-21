"""Firmenlogo für Kopfzeile und PDF-Abrechnung."""
from io import BytesIO
from pathlib import Path

from .db import datenordner, einstellungen

ARTEN = ("kopf", "pdf")
ERLAUBT = {"kopf": (".svg", ".png", ".jpg", ".jpeg"), "pdf": (".png", ".jpg", ".jpeg")}
MIME = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAX_GROESSE = 2 * 1024 * 1024


def _ordner() -> Path:
    p = datenordner() / "logo"
    p.mkdir(exist_ok=True)
    return p


def eigene_datei(art: str) -> Path | None:
    for f in sorted(_ordner().glob(f"{art}.*")):
        if f.suffix.lower() in ERLAUBT[art]:
            return f
    return None


def logo_pfad(art: str, e: dict | None = None) -> Path | None:
    """Pfad des hochgeladenen Firmenlogos (`kopf` oder `pdf`) oder None, wenn keins angezeigt wird."""
    e = e or einstellungen()
    if (e.get(f"logo_{art}") or "keins") != "eigen":
        return None
    return eigene_datei(art)


def speichere(art: str, datei) -> str | None:
    """Speichert ein hochgeladenes Logo. Gibt eine Fehlermeldung zurück oder None."""
    endung = Path(datei.filename or "").suffix.lower()
    erlaubt = ", ".join(e.lstrip(".").upper() for e in ERLAUBT[art] if e != ".jpeg")
    if endung not in ERLAUBT[art]:
        return f"Dieses Dateiformat geht hier nicht. Erlaubt: {erlaubt}."
    daten = datei.read()
    if not daten:
        return "Die Logo-Datei ist leer."
    if len(daten) > MAX_GROESSE:
        return "Die Logo-Datei ist größer als 2 MB."
    if endung == ".svg":
        if b"<svg" not in daten[:20000].lower():
            return "Die Datei ist keine gültige SVG-Grafik."
    else:
        try:
            from PIL import Image
            Image.open(BytesIO(daten)).verify()
        except Exception:  # noqa: BLE001 – jede Art von kaputtem Bild abfangen
            return "Die Datei ist kein gültiges Bild."
    for alt in _ordner().glob(f"{art}.*"):
        alt.unlink()
    (_ordner() / f"{art}{endung}").write_bytes(daten)
    return None


def version(pfad: Path | None) -> int:
    return int(pfad.stat().st_mtime) if pfad else 0
