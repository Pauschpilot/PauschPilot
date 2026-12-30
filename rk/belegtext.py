"""Erkannter Text auf Belegfotos (ab 2.1).

Den Text erkennt der Browser selbst (Tesseract.js, rk/static/belegtext.js) auf der aufbereiteten Fassung eines Fotos –
also auf dem gerade gezogenen Bild, das auch ins PDF kommt. Er schickt die Zeilen mit ihren Wörtern und deren Lage
(relativ zum Bild, 0 bis 1) an den Server. Hier wird das geprüft, auf ein festes, kleines Format gebracht und bei der
Anlage gespeichert (Spalte `text_json` in `bewirtung_dateien`), zusammen mit dem Stand der Fassung. Ändern sich Ecken,
Drehung oder Farbe, passt der Text nicht mehr zum Bild und gilt nicht mehr; dann erkennt der Browser neu.

Der erkannte Text ist nur eine Eingabehilfe: Er füllt auf Wunsch Felder im Formular. Maßgeblich bleibt das Foto.
"""
import json
import math
import unicodedata

MAX_ZEILEN = 300
MAX_WOERTER = 60        # je Zeile
MAX_ZEICHEN = 120       # je Wort
MAX_ANFRAGE = 2_000_000  # Bytes; ein voller Kassenbon braucht weniger als 100 KB
# Version der Sprachdaten (@tesseract.js-data, werkzeuge/ocr_holen.py). Der Browser speichert sie unter diesem Namen
# zwischen; mit einer neuen Version holt er sie neu.
SPRACHDATEN = "1.0.0"


class TextFehler(ValueError):
    """Ungültige Daten vom Browser – mit verständlichem Text."""


def _sauber(text) -> str:
    """Steuer- und Formatzeichen entfernen, Leerraum vereinheitlichen, Länge begrenzen."""
    zeichen = []
    for c in str(text):
        art = unicodedata.category(c)
        if c.isspace() or art.startswith("Z"):
            zeichen.append(" ")
        elif not art.startswith("C"):
            zeichen.append(c)
    return " ".join("".join(zeichen).split())[:MAX_ZEICHEN]


def _sicherheit(c) -> int:
    """Wie sicher die Erkennung eines Wortes ist (0 bis 100); Unsinn zählt als 0."""
    try:
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c):
            return 0
        return max(0, min(100, round(c)))
    except OverflowError:
        return 0


def _zahl(wert) -> float:
    try:
        if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not math.isfinite(wert):
            raise TextFehler("Ungültige Lage eines Wortes.")
        return min(1.0, max(0.0, float(wert)))
    except OverflowError:  # riesige ganze Zahl
        raise TextFehler("Ungültige Lage eines Wortes.") from None


def _rahmen(b) -> list[float]:
    """[x0, y0, x1, y1] relativ (0 bis 1), auf vier Stellen gerundet, links/oben vor rechts/unten."""
    if not isinstance(b, (list, tuple)) or len(b) != 4:
        raise TextFehler("Ungültige Lage eines Wortes.")
    x0, y0, x1, y1 = (_zahl(w) for w in b)
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def aufbereiten(roh) -> list[dict]:
    """Zeilen aus dem Browser prüfen und vereinheitlichen.
    Eingabe: {"zeilen": [{"woerter": [{"t": Text, "b": [x0, y0, x1, y1], "c": Sicherheit 0–100}, …]}, …]}
    Ergebnis: [{"text": …, "b": Rahmen der Zeile, "woerter": [{"t", "b", "c"}, …]}, …] – leere Zeilen fallen weg."""
    if not isinstance(roh, dict) or not isinstance(roh.get("zeilen"), list):
        raise TextFehler("Die Texterkennung hat kein gültiges Ergebnis geliefert.")
    if len(roh["zeilen"]) > MAX_ZEILEN:
        raise TextFehler(f"Mehr als {MAX_ZEILEN} Zeilen – das ist kein Beleg.")
    zeilen = []
    for z in roh["zeilen"]:
        woerter_roh = z.get("woerter") if isinstance(z, dict) else None
        if not isinstance(woerter_roh, list) or len(woerter_roh) > MAX_WOERTER:
            raise TextFehler("Ungültige Zeile im Ergebnis der Texterkennung.")
        woerter = []
        for w in woerter_roh:
            if not isinstance(w, dict):
                raise TextFehler("Ungültiges Wort im Ergebnis der Texterkennung.")
            text = _sauber(w.get("t", ""))
            if not text:
                continue
            woerter.append({"t": text, "b": _rahmen(w.get("b")), "c": _sicherheit(w.get("c"))})
        if not woerter:
            continue
        rahmen = [min(w["b"][0] for w in woerter), min(w["b"][1] for w in woerter),
                  max(w["b"][2] for w in woerter), max(w["b"][3] for w in woerter)]
        zeilen.append({"text": " ".join(w["t"] for w in woerter), "b": rahmen, "woerter": woerter})
    return zeilen


def speicherform(zeilen: list[dict], stand: str) -> str:
    return json.dumps({"stand": stand, "zeilen": zeilen}, ensure_ascii=False, separators=(",", ":"))


def gespeichert(anlage: dict) -> list[dict] | None:
    """Gespeicherte Zeilen einer Anlage – nur, wenn sie zur aktuellen Fassung (Stand) passen."""
    try:
        daten = json.loads(anlage.get("text_json") or "null")
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(daten, dict) or daten.get("stand") != anlage.get("stand") or not isinstance(daten.get("zeilen"), list):
        return None
    return daten["zeilen"]
