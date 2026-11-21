"""Auswertungen für die Statistik-Seite. Alle Geldbeträge in Cent."""
import math

from .dienste import MONATE, alle_nutzer, alle_reisen, anzeigename

# Kategorische Farben in fester Reihenfolge (geprüft mit dem Palette-Validator, Fläche #ffffff)
FARBE_1 = "#2a78d6"   # blau
FARBE_2 = "#eb6834"   # orange
FARBE_3 = "#1baf7a"   # aqua
GRAU = "#b9c3cf"      # Nebensache (ohne Pauschale, Weitere)

MONATE_KURZ = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]


def _schoene_obergrenze(wert: float) -> tuple[float, float]:
    """Runde Achsen-Obergrenze und Schrittweite (1-2-2,5-5er Raster), Werte in Euro."""
    if wert <= 0:
        return 100.0, 25.0
    roh = wert / 4
    zehner = 10 ** math.floor(math.log10(roh))
    for f in (1, 2, 2.5, 5, 10):
        schritt = f * zehner
        if schritt >= roh:
            break
    return schritt * math.ceil(wert / schritt), schritt


def jahre_mit_reisen(nutzer_ids) -> list[int]:
    return sorted({int(x["daten"]["ende"][:4]) for x in alle_reisen(nutzer=nutzer_ids)}, reverse=True)


def auswerten(jahr: int, steuersatz: float, nutzer_ids) -> dict:
    """Auswertung der Reisen der angegebenen Personen (eine eigene oder alle Mitarbeiter)."""
    reisen = [x for x in alle_reisen(nutzer=nutzer_ids) if x["ergebnis"] and int(x["daten"]["ende"][:4]) == jahr]
    namen = {i: anzeigename(n) for i, n in alle_nutzer().items()}

    monate = [{"nr": m, "name": MONATE[m - 1], "kurz": MONATE_KURZ[m - 1], "vma": 0, "fahrt": 0, "gesamt": 0, "reisen": 0}
              for m in range(1, 13)]
    summe = {"vma": 0, "fahrt": 0, "gesamt": 0, "brutto": 0, "kuerzung": 0, "tage": 0, "stunden": 0.0,
             "uebernachtung": 0}
    tagesarten = {"teil": 0, "voll": 0, "eintaegig": 0, "ohne": 0}
    ziele: dict[str, dict] = {}
    laender: dict[str, dict] = {}
    personen: dict[int, dict] = {}
    nicht_erstattet = {"betrag": 0, "reisen": 0}

    for x in reisen:
        d, erg = x["daten"], x["ergebnis"]
        s = erg["summen"]
        fahrt = s["fahrt"] + s["uebernachtung"]
        m = monate[int(d["ende"][5:7]) - 1]
        m["vma"] += s["vma"]
        m["fahrt"] += fahrt
        m["gesamt"] += s["gesamt"]
        m["reisen"] += 1
        for k in ("vma", "gesamt", "brutto", "kuerzung"):
            summe[k] += s[k]
        summe["fahrt"] += fahrt
        summe["uebernachtung"] += s["uebernachtung"]
        summe["tage"] += erg["anzahl_tage"]
        summe["stunden"] += erg["dauer_h"]
        for t in erg["tage"]:
            if not t["betrag"] and not t["kuerzung"]:
                tagesarten["ohne"] += 1
            elif t["art"] == "voll":
                tagesarten["voll"] += 1
            elif t["art"] in ("anreise", "abreise"):
                tagesarten["teil"] += 1
            else:
                tagesarten["eintaegig"] += 1
            land = t["land"].split(" – ")[0]
            eintrag = laender.setdefault(land, {"name": land, "betrag": 0, "tage": 0})
            eintrag["betrag"] += t["betrag"]
            eintrag["tage"] += 1
        z = ziele.setdefault(d["ziel"].strip(), {"name": d["ziel"].strip(), "betrag": 0, "reisen": 0})
        z["betrag"] += s["gesamt"]
        z["reisen"] += 1
        pe = personen.setdefault(x["nutzer_id"], {"name": namen.get(x["nutzer_id"], "unbekannt"), "betrag": 0,
                                                  "reisen": 0, "offen": 0})
        pe["betrag"] += s["gesamt"]
        pe["reisen"] += 1
        if not d.get("erstattet_am") and s["gesamt"]:
            pe["offen"] += s["gesamt"]
            nicht_erstattet["betrag"] += s["gesamt"]
            nicht_erstattet["reisen"] += 1

    ersparnis = round(summe["gesamt"] * steuersatz / 100)

    return {
        "jahr": jahr,
        "anzahl": len(reisen),
        "summe": summe,
        "ersparnis": ersparnis,
        "steuersatz": steuersatz,
        "schnitt": round(summe["gesamt"] / len(reisen)) if reisen else 0,
        "monate": monate,
        "saeulen": _saeulen(monate),
        "tagesarten": _segmente(tagesarten),
        "ziele": _rangliste(list(ziele.values()), "betrag", 8),
        "laender": _rangliste(list(laender.values()), "betrag", 8),
        "personen": _rangliste(list(personen.values()), "betrag", 8),
        "anzahl_personen": len(personen),
        "fahrt_name": "Fahrt und Übernachtung" if summe["uebernachtung"] else "Fahrtkosten",
        "nicht_erstattet": nicht_erstattet,
    }


def _saeulen(monate: list[dict]) -> dict:
    """Geometrie für das gestapelte Säulendiagramm (SVG, viewBox 720 × 260)."""
    breite, hoehe = 720, 260
    links, rechts, oben, unten = 56, 8, 14, 28
    plot_b, plot_h = breite - links - rechts, hoehe - oben - unten
    max_euro = max((m["gesamt"] for m in monate), default=0) / 100
    obergrenze, schritt = _schoene_obergrenze(max_euro)
    band = plot_b / 12
    balken = min(24.0, band * 0.55)

    def y(euro):
        return oben + plot_h - euro / obergrenze * plot_h

    linien = []
    wert = 0.0
    while wert <= obergrenze + 1e-9:
        linien.append({"y": round(y(wert), 1), "text": f"{wert:,.0f}".replace(",", ".") + " €"})
        wert += schritt
    spalten = []
    hoechster = max(range(12), key=lambda i: monate[i]["gesamt"]) if max_euro > 0 else None
    for i, m in enumerate(monate):
        x = links + band * i + (band - balken) / 2
        segmente = []
        basis = 0.0
        teile = [("vma", FARBE_1, "Verpflegung"), ("fahrt", FARBE_2, "Fahrtkosten")]
        sichtbare = [t for t in teile if m[t[0]] > 0]
        for nr, (schl, farbe, name) in enumerate(sichtbare):
            euro = m[schl] / 100
            y_unten = y(basis)
            y_oben = y(basis + euro)
            if nr > 0:
                y_unten -= 2  # 2px Lücke zwischen den Segmenten
            h = max(0.0, y_unten - y_oben)
            oberstes = nr == len(sichtbare) - 1
            segmente.append({"pfad": _saeulenpfad(x, y_oben, balken, h, oberstes), "farbe": farbe, "name": name})
            basis += euro
        spalten.append({
            "x": round(x, 1), "mitte": round(x + balken / 2, 1), "kurz": m["kurz"], "name": m["name"],
            "segmente": segmente, "vma": m["vma"], "fahrt": m["fahrt"], "gesamt": m["gesamt"], "reisen": m["reisen"],
            "kappe": round(y(basis) - 6, 1), "beschriften": i == hoechster,
            "treffer_x": round(links + band * i, 1), "treffer_b": round(band, 1),
        })
    return {"breite": breite, "hoehe": hoehe, "links": links, "rechts": breite - rechts, "basis": round(y(0), 1),
            "oben": oben, "linien": linien, "spalten": spalten, "unten_text": hoehe - 8}


def _saeulenpfad(x, y, b, h, abgerundet):
    if h <= 0:
        return ""
    r = min(4.0, h, b / 2) if abgerundet else 0
    x, y, b, h = round(x, 2), round(y, 2), round(b, 2), round(h, 2)
    if not r:
        return f"M{x},{y}h{b}v{h}h{-b}z"
    return (f"M{x},{y + h}V{y + r}Q{x},{y} {x + r},{y}H{x + b - r}Q{x + b},{y} {x + b},{y + r}V{y + h}z")


def _segmente(arten: dict) -> dict:
    namen = [("teil", "An- und Abreisetage", FARBE_1), ("voll", "Volle Tage", FARBE_2),
             ("eintaegig", "Eintägige Reisen", FARBE_3), ("ohne", "Ohne Pauschale", GRAU)]
    gesamt = sum(arten.values())
    teile = []
    for schl, name, farbe in namen:
        n = arten[schl]
        if n:
            anteil = n / gesamt * 100
            teile.append({"name": name, "farbe": farbe, "anzahl": n, "anteil": anteil,
                          "text_hell": schl != "ohne", "beschriften": anteil >= 9})
    return {"gesamt": gesamt, "teile": teile}


def _rangliste(eintraege: list[dict], feld: str, anzahl: int) -> dict:
    eintraege = sorted(eintraege, key=lambda e: e[feld], reverse=True)
    if len(eintraege) > anzahl:
        rest = eintraege[anzahl - 1:]
        eintraege = eintraege[:anzahl - 1] + [{
            "name": f"Weitere ({len(rest)})", "betrag": sum(e["betrag"] for e in rest),
            "reisen": sum(e.get("reisen", 0) for e in rest), "tage": sum(e.get("tage", 0) for e in rest),
            "offen": sum(e.get("offen", 0) for e in rest), "weitere": True}]
    hoechster = max((e[feld] for e in eintraege), default=0) or 1
    for e in eintraege:
        e["breite"] = round(e[feld] / hoechster * 100, 1)
    return {"eintraege": eintraege}
