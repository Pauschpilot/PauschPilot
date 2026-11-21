"""Firmenfarben: drei Grundfarben, aus denen alle Abstufungen berechnet werden.

Kopfzeile  – Hintergrund der oberen Leiste (muss dunkel genug für weiße Schrift sein)
Akzent     – Hauptknöpfe, Markierungen (Schrift darauf wird automatisch hell oder dunkel)
Zweitfarbe – Links, Auswahl, Überschriften im PDF (muss als Schrift auf hellem Grund lesbar sein)

Die Farben der Diagramme, der Tagesmarkierungen und der Warnhinweise bleiben bewusst fest,
weil dort die Farbe eine Bedeutung trägt.
"""
import re

FELDER = ("farbe_kopf", "farbe_akzent", "farbe_zweit")
STANDARD = {"farbe_kopf": "#0B2146", "farbe_akzent": "#FFBE00", "farbe_zweit": "#1F5FAF"}
NAMEN = {"farbe_kopf": "Kopfzeile", "farbe_akzent": "Akzentfarbe", "farbe_zweit": "Zweitfarbe"}

# Fertige Vorschläge – alle erfüllen die Kontrastregeln unten (siehe tests/test_farben.py)
VORLAGEN = [
    {"name": "PauschPilot", "farbe_kopf": "#0B2146", "farbe_akzent": "#FFBE00", "farbe_zweit": "#1F5FAF"},
    {"name": "Graphit", "farbe_kopf": "#24292F", "farbe_akzent": "#F59E0B", "farbe_zweit": "#2563A8"},
    {"name": "Petrol", "farbe_kopf": "#0D3B42", "farbe_akzent": "#F2C230", "farbe_zweit": "#0F6E7A"},
    {"name": "Waldgrün", "farbe_kopf": "#14392A", "farbe_akzent": "#E8C547", "farbe_zweit": "#2C7A4B"},
    {"name": "Bordeaux", "farbe_kopf": "#4A1020", "farbe_akzent": "#E9B44C", "farbe_zweit": "#9B2342"},
    {"name": "Violett", "farbe_kopf": "#2B1A4A", "farbe_akzent": "#F4A340", "farbe_zweit": "#6A45B8"},
]

WEISS = "#FFFFFF"
SCHWARZ = "#000000"
PAPIER = "#F1F4F8"  # Seitenhintergrund

MIN_KOPF = 7.0      # Kopfzeile gegen weiße Schrift (auch die hellgrauen Menüpunkte bleiben lesbar)
MIN_SCHRIFT = 4.5   # Text auf Fläche (WCAG AA)
MIN_TINTE = 12.0    # Grundschrift: sehr dunkel
PUFFER = 0.3        # Vorschläge liegen etwas über der Grenze


def normalisieren(text) -> str | None:
    """„#abc“, „abc“, „#aabbcc“ → „#AABBCC“; sonst None."""
    t = str(text or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", t):
        t = "".join(c * 2 for c in t)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", t):
        return None
    return "#" + t.upper()


def _rgb(farbe: str) -> tuple[int, int, int]:
    return int(farbe[1:3], 16), int(farbe[3:5], 16), int(farbe[5:7], 16)


def _hex(r, g, b) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(x))) for x in (r, g, b)))


def luminanz(farbe: str) -> float:
    def kanal(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (kanal(c) for c in _rgb(farbe))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def kontrast(a: str, b: str) -> float:
    la, lb = luminanz(a), luminanz(b)
    hell, dunkel = max(la, lb), min(la, lb)
    return (hell + 0.05) / (dunkel + 0.05)


def mischen(a: str, b: str, anteil_a: float) -> str:
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex(ra * anteil_a + rb * (1 - anteil_a), ga * anteil_a + gb * (1 - anteil_a),
                ba * anteil_a + bb * (1 - anteil_a))


def _bis_kontrast(farbe: str, gegen: str, ziel: float, richtung: str) -> str:
    """Mischt schrittweise Schwarz bzw. Weiß hinzu, bis der Kontrast zu `gegen` reicht."""
    zusatz = SCHWARZ if richtung == "dunkler" else WEISS
    for i in range(0, 101, 2):
        kandidat = mischen(farbe, zusatz, 1 - i / 100)
        if kontrast(kandidat, gegen) >= ziel:
            return kandidat
    return zusatz


def tinte(kopf: str) -> str:
    return _bis_kontrast(kopf, PAPIER, MIN_TINTE, "dunkler")


def schrift_auf(flaeche: str, dunkel: str) -> str:
    """Dunkle oder weiße Schrift, je nachdem was auf der Fläche besser lesbar ist."""
    return dunkel if kontrast(flaeche, dunkel) >= kontrast(flaeche, WEISS) else WEISS


def werte(e: dict) -> dict:
    """Die drei Grundfarben aus den Einstellungen (ungültige Werte → Standard)."""
    return {f: normalisieren(e.get(f)) or STANDARD[f] for f in FELDER}


def ist_standard(e: dict) -> bool:
    return werte(e) == STANDARD


def variablen(w: dict) -> dict:
    kopf, akzent, zweit = w["farbe_kopf"], w["farbe_akzent"], w["farbe_zweit"]
    t = tinte(kopf)
    return {
        "--kopf": kopf,
        "--tinte": t,
        "--gelb": akzent,
        "--gelb-hell": mischen(akzent, WEISS, 0.2),
        "--gelb-dunkel": mischen(akzent, SCHWARZ, 0.9),
        "--auf-gelb": schrift_auf(akzent, t),
        "--petrol": zweit,
        "--petrol-dunkel": mischen(zweit, SCHWARZ, 0.78),
        "--petrol-hell": mischen(zweit, WEISS, 0.11),
        "--petrol-rand": mischen(zweit, WEISS, 0.3),
    }


def css(e: dict) -> str:
    """CSS-Variablen für <style>:root{…}; leer, solange die Standardfarben gelten."""
    if ist_standard(e):
        return ""
    return "".join(f"{k}:{v};" for k, v in variablen(werte(e)).items())


def kopffarbe(e: dict) -> str:
    return werte(e)["farbe_kopf"]


def pdf_ueberschrift(e: dict) -> str:
    """Farbe der Abschnittsüberschriften im PDF."""
    if ist_standard(e):
        return "#174C8C"
    return mischen(werte(e)["farbe_zweit"], SCHWARZ, 0.78)


def pruefen(roh: dict) -> tuple[dict, dict]:
    """Prüft eingegebene Farben. Liefert (normalisierte Werte, Fehler je Feld mit Vorschlag)."""
    w, fehler = {}, {}
    for f in FELDER:
        wert = normalisieren(roh.get(f))
        if wert is None:
            fehler[f] = {"text": f"{NAMEN[f]}: bitte eine Farbe als Hex-Wert angeben, z. B. {STANDARD[f]}.",
                         "vorschlag": STANDARD[f]}
            wert = STANDARD[f]
        w[f] = wert
    if "farbe_kopf" not in fehler and kontrast(w["farbe_kopf"], WEISS) < MIN_KOPF:
        fehler["farbe_kopf"] = {
            "text": "Kopfzeile: zu hell für die weiße Schrift und das Logo in der oberen Leiste.",
            "vorschlag": _bis_kontrast(w["farbe_kopf"], WEISS, MIN_KOPF + PUFFER, "dunkler")}
    if "farbe_zweit" not in fehler and kontrast(w["farbe_zweit"], PAPIER) < MIN_SCHRIFT:
        fehler["farbe_zweit"] = {
            "text": "Zweitfarbe: zu hell – Links und Überschriften wären auf dem hellen Hintergrund schwer lesbar.",
            "vorschlag": _bis_kontrast(w["farbe_zweit"], PAPIER, MIN_SCHRIFT + PUFFER, "dunkler")}
    if "farbe_akzent" not in fehler:
        # gegen die Schriftfarbe, die nach einer Korrektur der Kopfzeile gilt
        t = tinte(fehler["farbe_kopf"]["vorschlag"] if "farbe_kopf" in fehler else w["farbe_kopf"])
        if max(kontrast(w["farbe_akzent"], t), kontrast(w["farbe_akzent"], WEISS)) < MIN_SCHRIFT:
            fehler["farbe_akzent"] = {
                "text": "Akzentfarbe: weder helle noch dunkle Schrift wäre auf den Knöpfen gut lesbar.",
                "vorschlag": _bis_kontrast(w["farbe_akzent"], t, MIN_SCHRIFT + PUFFER, "heller")}
    return w, fehler
