import math
from datetime import datetime

WOCHENTAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def euro(cent, zeichen=True) -> str:
    cent = int(cent or 0)
    vorz = "-" if cent < 0 else ""
    cent = abs(cent)
    ganz = f"{cent // 100:,}".replace(",", ".")
    text = f"{vorz}{ganz},{cent % 100:02d}"
    return f"{text} €" if zeichen else text


def euro_ganz(cent) -> str:
    """Ganze Euro, kaufmännisch gerundet: 123456 -> 1.235 €"""
    euro = int((int(cent or 0) + 50) // 100)
    return f"{euro:,}".replace(",", ".") + " €"


def datum(wert, mit_tag=False) -> str:
    if not wert:
        return ""
    if isinstance(wert, str):
        wert = datetime.fromisoformat(wert)
    d = wert.date() if isinstance(wert, datetime) else wert
    text = f"{d:%d.%m.%Y}"
    return f"{WOCHENTAGE[d.weekday()]} {text}" if mit_tag else text


def zeit(wert) -> str:
    if isinstance(wert, str):
        wert = datetime.fromisoformat(wert)
    return f"{wert:%H:%M}"


def stunden(h) -> str:
    h = float(h or 0)
    std = int(h)
    minuten = int(round((h - std) * 60))
    if minuten == 60:
        std, minuten = std + 1, 0
    return f"{std}:{minuten:02d} Std."


def zahl_de(x) -> str:
    x = float(x or 0)
    if not math.isfinite(x):  # alter, kaputter Wert in der Datenbank – Seite trotzdem anzeigen
        return "?"
    if x == int(x):
        return f"{int(x):,}".replace(",", ".")
    return f"{x:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def zahl_eingabe(x) -> str:
    """Zahl für ein Eingabefeld: ohne Tausenderpunkt, mit Komma, nicht gerundet (1234.25 → „1234,25“).
    `zahl_de` ist für die Anzeige gedacht – es rundet auf eine Nachkommastelle und setzt Tausenderpunkte."""
    x = float(x or 0)
    if not math.isfinite(x):
        return ""
    if x == int(x):
        return str(int(x))
    return f"{x:.3f}".rstrip("0").rstrip(".").replace(".", ",")


def zeitraum(beginn, ende) -> str:
    b = datetime.fromisoformat(beginn) if isinstance(beginn, str) else beginn
    e = datetime.fromisoformat(ende) if isinstance(ende, str) else ende
    if b.date() == e.date():
        return f"{b:%d.%m.%Y}, {b:%H:%M}–{e:%H:%M}"
    return f"{b:%d.%m.%Y} {b:%H:%M} – {e:%d.%m.%Y} {e:%H:%M}"


def mahlzeiten(tag: dict) -> str:
    teile = [n for k, n in (("f", "F"), ("m", "M"), ("a", "A")) if tag.get(k)]
    return " ".join(teile)
