"""Digitale Unterschrift je Person – wird auf Wunsch in die PDF-Abrechnung gedruckt.

Hochgeladen wird ein Foto oder Scan (PNG oder JPG). PauschPilot schneidet den Rand ab, macht den
hellen Hintergrund durchsichtig und speichert das Ergebnis als PNG in der Datenbank (Tabelle
`unterschriften`). So ist die Unterschrift automatisch in jeder Sicherung enthalten."""
from io import BytesIO

from .db import jetzt, verbindung

MAX_GROESSE = 8 * 1024 * 1024       # Handyfotos sind oft einige MB groß
ERLAUBT = (".png", ".jpg", ".jpeg")
MAX_BREITE, MAX_HOEHE = 900, 300    # reicht für den Druck, hält die Datenbank klein
HELL, DUNKEL = 225, 90              # Helligkeit: ab HELL durchsichtig, bis DUNKEL voll deckend


def aufbereiten(daten: bytes) -> bytes:
    """Macht aus einem Foto oder Scan ein freigestelltes PNG. Wirft ValueError mit verständlichem Text."""
    if not daten:
        raise ValueError("Die Datei ist leer.")
    if len(daten) > MAX_GROESSE:
        raise ValueError("Die Datei ist größer als 8 MB.")
    from PIL import Image, ImageOps

    try:
        Image.open(BytesIO(daten)).verify()
        bild = Image.open(BytesIO(daten))
        if bild.format not in ("PNG", "JPEG"):
            raise ValueError
        if bild.width * bild.height > 40_000_000:  # mehr als 40 Megapixel braucht keine Unterschrift
            raise ValueError
        bild.load()
    except Exception:  # noqa: BLE001 – jede Art von kaputtem oder zu großem Bild abfangen
        raise ValueError("Die Datei ist kein gültiges Bild (PNG oder JPG bis 40 Megapixel).") from None
    bild = ImageOps.exif_transpose(bild)  # Handyfotos richtig herum drehen
    # Durchsichtige Bereiche (z. B. am Tablet gezeichnet) zuerst auf Weiß legen
    rgba = bild.convert("RGBA")
    weiss = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    rgb = Image.alpha_composite(weiss, rgba).convert("RGB")
    grau = ImageOps.autocontrast(rgb.convert("L"), cutoff=1)
    # Deckkraft aus der Helligkeit: Papier wird durchsichtig, die Tinte bleibt in ihrer Farbe
    alpha = grau.point(lambda w: 0 if w >= HELL else 255 if w <= DUNKEL else int((HELL - w) * 255 / (HELL - DUNKEL)))
    rahmen = alpha.point(lambda w: 255 if w > 40 else 0).getbbox()
    if rahmen is None:
        raise ValueError("Auf dem Bild ist keine Unterschrift zu erkennen. Am besten mit dunklem Stift auf weißem Papier.")
    links, oben, rechts, unten = rahmen
    rand = max(4, (unten - oben) // 12)
    rahmen = (max(links - rand, 0), max(oben - rand, 0), min(rechts + rand, rgb.width), min(unten + rand, rgb.height))
    ergebnis = rgb.crop(rahmen)
    ergebnis.putalpha(alpha.crop(rahmen))
    ergebnis.thumbnail((MAX_BREITE, MAX_HOEHE))
    puffer = BytesIO()
    ergebnis.save(puffer, format="PNG", optimize=True)  # neu gespeichert: ohne Kamera- und Ortsdaten
    return puffer.getvalue()


def laden(nutzer_id: int | None) -> bytes | None:
    if nutzer_id is None:
        return None
    zeile = verbindung().execute("SELECT bild FROM unterschriften WHERE nutzer_id = ?", (nutzer_id,)).fetchone()
    return bytes(zeile[0]) if zeile else None


def hochgeladen_am(nutzer_id: int | None) -> str | None:
    if nutzer_id is None:
        return None
    zeile = verbindung().execute("SELECT hochgeladen FROM unterschriften WHERE nutzer_id = ?",
                                 (nutzer_id,)).fetchone()
    return zeile[0] if zeile else None


def speichern(nutzer_id: int, png: bytes) -> None:
    verbindung().execute(
        "INSERT INTO unterschriften (nutzer_id, bild, hochgeladen) VALUES (?, ?, ?) "
        "ON CONFLICT(nutzer_id) DO UPDATE SET bild = excluded.bild, hochgeladen = excluded.hochgeladen",
        (nutzer_id, png, jetzt()))


def loeschen(nutzer_id: int) -> None:
    verbindung().execute("DELETE FROM unterschriften WHERE nutzer_id = ?", (nutzer_id,))
