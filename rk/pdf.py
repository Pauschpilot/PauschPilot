"""PDF-Abrechnung (Eigenbeleg) mit ReportLab."""
import logging
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .berechnung import ART_TEXT, mahlzeiten_wert
from . import farben
from .formate import datum, euro, mahlzeiten, stunden, zahl_de, zeitraum
from .marke import MAX_PIXEL as LOGO_MAX_PIXEL

# Was im PDF nur weggelassen wird (Logo, Unterschriftsbild), steht als Warnung im Protokoll des Containers
log = logging.getLogger(__name__)

TINTE = colors.HexColor("#0B2146")
PETROL = colors.HexColor("#174C8C")
LINIE = colors.HexColor("#C9D2D8")
HELL = colors.HexColor("#EEF2F4")
GRAU = colors.HexColor("#556274")
ROT = colors.HexColor("#A9432B")
ROT_HELL = colors.HexColor("#F7E4DE")
MAHLZEIT_NAME = {"f": "Frühstück", "m": "Mittagessen", "a": "Abendessen"}

S = {
    "titel": ParagraphStyle("titel", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=TINTE),
    "unter": ParagraphStyle("unter", fontName="Helvetica", fontSize=10, leading=13, textColor=GRAU),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=PETROL,
                         spaceBefore=10, spaceAfter=4, keepWithNext=1),  # Überschrift nie allein am Seitenende
    "h3": ParagraphStyle("h3", fontName="Helvetica-Bold", fontSize=9.5, leading=12, textColor=TINTE),
    "text": ParagraphStyle("text", fontName="Helvetica", fontSize=8.5, leading=11, textColor=TINTE),
    "klein": ParagraphStyle("klein", fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=GRAU),
    "zelle": ParagraphStyle("zelle", fontName="Helvetica", fontSize=8, leading=10, textColor=TINTE),
    "zelle_r": ParagraphStyle("zelle_r", fontName="Helvetica", fontSize=8, leading=10, textColor=TINTE,
                              alignment=TA_RIGHT),
    "kopf_r": ParagraphStyle("kopf_r", fontName="Helvetica", fontSize=8.5, leading=11, textColor=TINTE,
                             alignment=TA_RIGHT),
}


def _p(text, stil="zelle"):
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), S[stil])


def _kurz(text, laenge: int = 200) -> str:
    """Text für eine Tabellenzelle begrenzen. Eine Zelle kann nicht über zwei Seiten laufen – ein sehr langer Text
    (z. B. aus einer älteren Version ohne Längengrenze) würde die ganze Abrechnung verhindern."""
    text = str(text or "")
    return text if len(text) <= laenge else text[:laenge - 1].rstrip() + "…"


def _kuerzung_zelle(t: dict):
    """Spalte „Kürzung“: Betrag, oder bei welcher Reise die Mahlzeit dieses Tages abgezogen wird."""
    if t["kuerzung"]:
        return euro(-t["kuerzung"])
    if t.get("kuerzung_bei"):
        return _p(f"bei {t['kuerzung_bei']}", "zelle_r")
    return "–"


def hotel_verpflegung(reisen) -> list[dict]:
    """Mahlzeiten bei Unternehmer-Reisen, die nicht von der Pauschale abgezogen wurden (BMF-Schreiben vom
    23.12.2014) und deshalb aus der Hotelrechnung herauszurechnen sind – je Tag mit Betrag in Cent."""
    liste = []
    for x in reisen:
        for t in x["ergebnis"]["tage"]:
            if t.get("kuerzen", True) is not False:
                continue  # Arbeitnehmer bzw. Reisen von vor dieser Regel: dort wurde gekürzt
            wert = mahlzeiten_wert(dict(t, weitere_mahlzeiten=None))
            if wert:
                liste.append({"nr": x["daten"]["nr"], "datum": t["datum"], "betrag": wert,
                              "mahlzeiten": ", ".join(n for k, n in MAHLZEIT_NAME.items() if t.get(k))})
    return liste


def _hotel_vermerk(liste, breite):
    """Roter Vermerk für Buchhaltung und Steuerberater auf der ersten Seite."""
    rot = ParagraphStyle("rot", parent=S["text"], textColor=ROT)
    rot_fett = ParagraphStyle("rot_fett", parent=rot, fontName="Helvetica-Bold", fontSize=9.5, leading=12)
    summe = sum(x["betrag"] for x in liste)
    zeilen = "<br/>".join(f"{escape(x['nr'])}, {datum(x['datum'], True)}: {escape(x['mahlzeiten'])} – {euro(x['betrag'])}"
                          for x in liste)
    inhalt = [
        Paragraph("Hinweis für den Steuerberater: Frühstück und andere Mahlzeiten nicht abgezogen", rot_fett),
        Spacer(1, 3),
        Paragraph("Bei Unternehmern kürzen gestellte Mahlzeiten die Verpflegungspauschale nicht (BMF-Schreiben vom "
                  "23.12.2014). Die Pauschalen in dieser Abrechnung sind deshalb ungekürzt. Sind die Mahlzeiten in "
                  "einer Hotelrechnung enthalten, müssen sie dort als Verpflegung herausgerechnet werden und gehören "
                  "nicht zu den Übernachtungskosten (ohne getrennten Ausweis: Frühstück 20 %, Mittag- und Abendessen "
                  "je 40 % des 24-Stunden-Satzes):", rot),
        Spacer(1, 3),
        Paragraph(zeilen, rot),
        Spacer(1, 3),
        Paragraph(f"<b>Aus den Hotelrechnungen herauszurechnen: {euro(summe)}</b>", rot),
    ]
    kasten = Table([[inhalt]], colWidths=[breite])
    kasten.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1.2, ROT), ("BACKGROUND", (0, 0), (-1, -1), ROT_HELL),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return kasten


def _tabelle(daten, breiten, rechts_ab=None, summe=False):
    t = Table(daten, colWidths=breiten, repeatRows=1)
    stil = [
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5),
        ("TEXTCOLOR", (0, 0), (-1, 0), GRAU),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, TINTE),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
        ("TEXTCOLOR", (0, 1), (-1, -1), TINTE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 1), (-1, -2 if summe else -1), 0.3, LINIE),
    ]
    if rechts_ab is not None:
        stil.append(("ALIGN", (rechts_ab, 0), (-1, -1), "RIGHT"))
    if summe:
        stil += [("LINEABOVE", (0, -1), (-1, -1), 0.8, TINTE), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8)]
    t.setStyle(TableStyle(stil))
    return t


def _logo(pfad, max_hoehe=13 * mm, max_breite=62 * mm):
    if not pfad:
        return None
    try:
        b, h = ImageReader(str(pfad)).getSize()
    except Exception as fehler:  # noqa: BLE001 – defektes Logo soll die Abrechnung nicht verhindern
        log.warning("Logo %s nicht lesbar, PDF ohne Logo: %s", Path(pfad).name, fehler)
        return None
    if b * h > LOGO_MAX_PIXEL:  # älteres Logo von vor der Pixelgrenze: lieber ohne als den Server lahmlegen
        log.warning("Logo %s hat %d × %d Pixel (mehr als erlaubt), PDF ohne Logo", Path(pfad).name, b, h)
        return None
    faktor = min(max_hoehe / h, max_breite / b)
    bild = Image(_logo_verkleinert(pfad, b * faktor, h * faktor), width=b * faktor, height=h * faktor)
    bild.hAlign = "RIGHT"
    return bild


LOGO_DPI = 300


def _logo_verkleinert(pfad, breite, hoehe):
    """Große Logos auf Druckauflösung (300 dpi) verkleinern. Sonst steckt in jeder PDF-Abrechnung ein Bild mit
    Pixeln, die niemand sieht, und die Sicherung wächst unnötig schnell. Kleine Logos bleiben, wie sie sind."""
    ziel = (max(1, round(breite / 72 * LOGO_DPI)), max(1, round(hoehe / 72 * LOGO_DPI)))
    try:
        from PIL import Image as Bild
        with Bild.open(pfad) as quelle:
            if quelle.width <= ziel[0] * 1.2:
                return str(pfad)
            jpeg = quelle.format == "JPEG"
            kleiner = quelle.convert("RGB" if jpeg else "RGBA").resize(ziel, Bild.LANCZOS)
        puffer = BytesIO()
        if jpeg:
            kleiner.save(puffer, "JPEG", quality=90)
        else:
            kleiner.save(puffer, "PNG", optimize=True)
        puffer.seek(0)
        return puffer
    except Exception as fehler:  # noqa: BLE001 – im Zweifel das Logo unverändert nehmen
        log.warning("Logo %s nicht verkleinert, nehme es unverändert: %s", Path(pfad).name, fehler)
        return str(pfad)


ARTEN = {
    "unternehmer": "Unternehmer / Gesellschafter (Betriebsausgaben)",
    "geschaeftsfuehrer": "Erstattung an Arbeitnehmer / Geschäftsführer",
    "mitarbeiter": "Erstattung an Mitarbeiter (steuerfrei nach § 3 Nr. 16 EStG)",
}


def _unterschrift_bild(daten: bytes | None, max_breite, max_hoehe=15 * mm):
    """Hochgeladene Unterschrift (PNG) für das Unterschriftsfeld, oder None."""
    if not daten:
        return None
    try:
        b, h = ImageReader(BytesIO(daten)).getSize()
    except Exception as fehler:  # noqa: BLE001 – eine defekte Unterschrift soll die Abrechnung nicht verhindern
        log.warning("Unterschrift nicht lesbar, PDF ohne Unterschriftsbild: %s", fehler)
        return None
    faktor = min(max_hoehe / h, max_breite / b)
    bild = Image(BytesIO(daten), width=b * faktor, height=h * faktor)
    bild.hAlign = "LEFT"
    return bild


def _ort_und_unterschrift(ort_datum: str, daten: bytes | None, breite):
    """Feld bei Mitarbeiter-Abrechnungen: links Ort und Datum, rechts die Unterschrift."""
    bild = _unterschrift_bild(daten, breite * 0.5)
    if not ort_datum and bild is None:
        return ""
    t = Table([[_p(ort_datum, "text") if ort_datum else "", bild or ""]], colWidths=[breite * 0.48, breite * 0.52])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    return t


def erzeuge(*, reisen, posten, e, nr, zeitraum_text, vorschau=False, logo=None, reisender="",
            art="unternehmer", ort_datum="", unterschrift: bytes | None = None,
            unterschrift_ag: bytes | None = None) -> bytes:
    """`ort_datum` (z. B. „Musterstadt, 25.11.2026“) und die Unterschriften (PNG) sind freiwillig:
    Fehlen sie, bleiben die Felder zum Ausfüllen von Hand frei."""
    puffer = BytesIO()
    erstellt = datetime.now()
    unternehmer = art == "unternehmer"
    rechtsgrundlage = (
        "§ 4 Abs. 5 Satz 1 Nr. 5 EStG i. V. m. § 9 Abs. 4a EStG" if unternehmer
        else "§ 9 Abs. 4a EStG, steuerfreie Erstattung nach § 3 Nr. 16 EStG"
    )

    def seite(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GRAU)
        canvas.drawString(18 * mm, 10 * mm,
                          f"{nr}  |  Rechtsgrundlage: {rechtsgrundlage}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Erstellt mit PauschPilot  |  Seite {doc.page}")
        if vorschau:
            canvas.setFont("Helvetica-Bold", 54)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.15, alpha=0.12))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "VORSCHAU")
        canvas.restoreState()

    stil_h2 = ParagraphStyle("h2_firma", parent=S["h2"], textColor=colors.HexColor(farben.pdf_ueberschrift(e)))

    doc = SimpleDocTemplate(puffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Reisekostenabrechnung {nr}", author=reisender or "")
    breite = A4[0] - 36 * mm
    teile = []

    links = [Paragraph("Reisekostenabrechnung", S["titel"]),
             Paragraph("Verpflegungsmehraufwand und Fahrtkosten", S["unter"])]
    rechts = Paragraph(
        f"<b>{escape(nr)}</b><br/>Zeitraum: {escape(zeitraum_text)}<br/>Erstellt: {erstellt:%d.%m.%Y %H:%M}"
        + ("<br/><font color='#B5482E'><b>Vorschau – nicht festgeschrieben</b></font>" if vorschau else ""),
        S["kopf_r"],
    )
    logo_bild = _logo(logo)
    if logo_bild is not None:
        rechts = [logo_bild, Spacer(1, 4 * mm), rechts]
    kopf = Table([[links, rechts]], colWidths=[breite * 0.6, breite * 0.4])
    kopf.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    teile += [kopf, Spacer(1, 6)]

    ort = " ".join(x for x in (e.get("firma_plz"), e.get("firma_ort")) if x)
    adresse = ", ".join(x for x in (e.get("firma_strasse"), ort, e.get("firma_land")) if x)
    adresse = adresse or (e.get("anschrift") or "").replace("\n", ", ")
    wer = []
    if e.get("firma"):
        wer.append(f"<b>{escape(e['firma'])}</b>")
    if adresse:
        wer.append(escape(adresse))
    if reisender:
        wer.append(f"Reisende/r: {escape(reisender)}")
    if wer:
        teile.append(Paragraph("<br/>".join(wer), S["text"]))
    teile.append(Paragraph(f"Abrechnung als: {escape(ARTEN.get(art, ARTEN['unternehmer']))}", S["klein"]))

    # Übersicht
    teile.append(Paragraph("Übersicht der Reisen", stil_h2))
    daten = [["Nr.", "Zeitraum", "Ziel / Anlass", "Verpflegung", "Fahrt", "Gesamt"]]
    summen = {"vma": 0, "fahrt": 0, "uebernachtung": 0, "gesamt": 0, "kuerzung": 0, "brutto": 0}
    for x in reisen:
        d, s = x["daten"], x["ergebnis"]["summen"]
        for k in summen:
            summen[k] += s.get(k, 0)
        daten.append([
            _p(d["nr"]), _p(zeitraum(d["beginn"], d["ende"])),
            _p(f"{_kurz(d['ziel'])} ({d['land']})\n{_kurz(d['anlass'])}"
               + (f" – {_kurz(d['kunde'])}" if d.get("kunde") else "")),
            _p(euro(s["vma"]), "zelle_r"), _p(euro(s["fahrt"] + s["uebernachtung"]), "zelle_r"),
            _p(euro(s["gesamt"]), "zelle_r"),
        ])
    daten.append(["", "", f"Summe ({len(reisen)} Reisen)", euro(summen["vma"]),
                  euro(summen["fahrt"] + summen["uebernachtung"]), euro(summen["gesamt"])])
    teile.append(_tabelle(daten, [20 * mm, 38 * mm, breite - 128 * mm, 24 * mm, 22 * mm, 24 * mm], 3, True))

    # Zusammenfassung
    zeilen = [
        ["Verpflegungspauschalen vor Kürzung", euro(summen["brutto"])],
        ["Kürzung für gestellte Mahlzeiten", euro(-summen["kuerzung"])],
        ["Verpflegungsmehraufwand", euro(summen["vma"])],
    ]
    if summen["fahrt"]:
        zeilen.append(["Fahrtkosten (eigener Pkw)", euro(summen["fahrt"])])
    if summen["uebernachtung"]:
        zeilen.append(["Übernachtungspauschalen", euro(summen["uebernachtung"])])
    zeilen.append(["Gesamtbetrag", euro(summen["gesamt"])])
    zt = Table(zeilen, colWidths=[70 * mm, 30 * mm], hAlign="RIGHT")
    zt.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("TEXTCOLOR", (0, 0), (-1, -1), TINTE), ("LINEABOVE", (0, -1), (-1, -1), 0.8, TINTE),
        ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9.5), ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    teile += [Spacer(1, 6), zt]

    # Unternehmer: Mahlzeiten, die stattdessen aus der Hotelrechnung herauszurechnen sind
    hotel = hotel_verpflegung(reisen) if unternehmer else []
    if hotel:
        teile += [Spacer(1, 8), _hotel_vermerk(hotel, breite)]

    # Kontierung
    teile.append(Paragraph("Buchungsvorschlag (DATEV)", stil_h2))
    daten = [["Belegdatum", "Beleg", "Buchungstext", "Konto", "Gegenkonto", "Betrag"]]
    for p in posten:
        daten.append([datum(p["datum"]), p["beleg"], _p(_kurz(p["text"])), p["konto"], p["gegenkonto"],
                      euro(p["betrag"])])
    teile.append(_tabelle(daten, [20 * mm, 22 * mm, breite - 108 * mm, 16 * mm, 22 * mm, 28 * mm], 3))

    # Einzelnachweis – die Überschrift gehört in den Block der ersten Reise, damit sie nie allein am Seitenende steht
    ueberschrift = [Paragraph("Einzelnachweis je Reise", stil_h2)]
    for x in reisen:
        d, erg = x["daten"], x["ergebnis"]
        titel = f"{escape(d['nr'])}  {escape(_kurz(d['ziel']))} – {escape(_kurz(d['anlass']))}"
        block = ueberschrift + [Paragraph(titel, S["h3"])]
        ueberschrift = []
        info = (f"{zeitraum(d['beginn'], d['ende'])}, Abwesenheit {stunden(erg['dauer_h'])}, "
                f"Land: {d['land']}")
        if d.get("kunde"):
            info += f", Kunde/Projekt: {d['kunde']}"
        if erg.get("km"):
            info += f", {zahl_de(erg['km'])} km × {euro(erg['km_satz_cent'])}"
        naechte = [t for t in erg["tage"] if t.get("u") and t.get("nacht")]
        if erg.get("naechte") and not naechte:  # Abrechnungen aus Version 1.8 und älter
            info += f", {erg['naechte']} Übernachtung(en) pauschal"
        block.append(_p(info, "klein"))
        daten = [["Datum", "Art", "Abwesend", "Land", "Pauschale", "Mahlzeiten", "Kürzung", "Betrag"]]
        hinweise = []
        for t in erg["tage"]:
            daten.append([datum(t["datum"], True), ART_TEXT[t["art"]], stunden(t["stunden"]), _p(t["land"]),
                          euro(t["brutto"]), mahlzeiten(t) or "–", _kuerzung_zelle(t),
                          euro(t["betrag"])])
            for h in t["hinweise"]:
                if h not in hinweise:
                    hinweise.append(h)
        s = erg["summen"]
        daten.append(["", "", "", "", euro(s["brutto"]), "", euro(-s["kuerzung"]) if s["kuerzung"] else "–",
                      euro(s["vma"])])
        block.append(Spacer(1, 2))
        block.append(_tabelle(daten, [24 * mm, 34 * mm, 18 * mm, breite - 148 * mm, 18 * mm, 18 * mm, 18 * mm, 18 * mm],
                              4, True))
        if naechte:
            teile_n = []
            for t in naechte:
                tag = datetime.fromisoformat(t["datum"])
                folgetag = tag + timedelta(days=1)
                teile_n.append(f"{tag:%d.}/{folgetag:%d.%m.} {t['land']} {euro(t['nacht'])}")
            block.append(_p(f"Übernachtung ohne Hotelrechnung (Pauschale des Übernachtungslandes): "
                            f"{'; '.join(teile_n)} – zusammen {euro(s['uebernachtung'])}", "klein"))
        for h in hinweise + [w for w in erg.get("warnungen", []) if w not in hinweise]:
            block.append(_p("Hinweis: " + h, "klein"))
        if d.get("notiz"):
            block.append(_p("Notiz: " + d["notiz"], "klein"))
        block.append(Spacer(1, 8))
        teile.append(KeepTogether(block))
    teile += ueberschrift  # ohne Reisen (kommt praktisch nicht vor)

    if unternehmer and not summen["kuerzung"]:
        # Bei Unternehmern kürzen Mahlzeiten nicht (BMF-Schreiben vom 23.12.2014)
        teile.append(_p("Mahlzeiten: F = Frühstück, M = Mittagessen, A = Abendessen. Bei Unternehmern kürzen sie die "
                        "Pauschale nicht (BMF-Schreiben vom 23.12.2014). In einer Hotelrechnung enthaltene Verpflegung "
                        "ist dort herauszurechnen (Frühstück 20 %, Mittag- und Abendessen je 40 % des 24-Stunden-Satzes "
                        "des jeweiligen Landes).", "klein"))
    else:
        teile.append(_p("Mahlzeiten: F = Frühstück (Kürzung 20 %), M = Mittagessen, A = Abendessen (je 40 % des "
                        "24-Stunden-Satzes des jeweiligen Landes).", "klein"))
    teile.append(Spacer(1, 14))
    bestaetigung = ("Ich bestätige, dass die Reisen betrieblich veranlasst waren und die Angaben vollständig "
                    "und richtig sind.")
    feld = breite * 0.42
    ort_text = _p(ort_datum, "text") if ort_datum else ""
    if art == "mitarbeiter":
        # Je Feld: Ort und Datum, daneben die Unterschrift – so wie man es von Hand schreiben würde
        oben = [_ort_und_unterschrift(ort_datum, unterschrift, feld), "",
                _ort_und_unterschrift(ort_datum, unterschrift_ag, feld)]
        unterschrift_tabelle = Table([oben, ["Ort, Datum, Unterschrift Reisende/r", "",
                                             "Sachlich geprüft und genehmigt (Arbeitgeber)"]],
                                     colWidths=[feld, breite * 0.1, feld], rowHeights=[18 * mm, 5 * mm])
    else:
        unterschrift_tabelle = Table([[ort_text, "", _unterschrift_bild(unterschrift, feld) or ""],
                                      ["Ort, Datum", "", "Unterschrift"]],
                                     colWidths=[feld, breite * 0.1, feld], rowHeights=[18 * mm, 5 * mm])
    unterschrift_tabelle.setStyle(TableStyle([
        ("LINEABOVE", (0, 1), (0, 1), 0.6, TINTE), ("LINEABOVE", (2, 1), (2, 1), 0.6, TINTE),
        ("FONT", (0, 1), (-1, 1), "Helvetica", 7.5), ("TEXTCOLOR", (0, 1), (-1, 1), GRAU),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, 0), 0),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"), ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
    ]))
    teile.append(KeepTogether([_p(bestaetigung, "text"), unterschrift_tabelle]))

    doc.build(teile, onFirstPage=seite, onLaterPages=seite)
    return puffer.getvalue()


BEWIRTUNG_GRUNDLAGE = "§ 4 Abs. 5 Satz 1 Nr. 2 EStG"


def _zeitpunkt(wert) -> str:
    """„2026-11-27T21:41:05“ → „27.11.2026 um 21:41 Uhr“."""
    if not wert:
        return ""
    t = datetime.fromisoformat(wert) if isinstance(wert, str) else wert
    return f"{t:%d.%m.%Y} um {t:%H:%M} Uhr"


def _anlagen_zeilen(anlagen: list[dict], start: int) -> list[str]:
    """„1. Rechnung (Foto, Seite 2)“ – je Anlage mit den Seiten im fertigen PDF."""
    zeilen, seite = [], start
    for i, a in enumerate(anlagen, 1):
        n = a["seiten"] if a["typ"] == "pdf" else 1
        bereich = f"Seite {seite}" if n == 1 else f"Seiten {seite}–{seite + n - 1}"
        zeilen.append(f"{i}. {a['art_text']} ({'PDF' if a['typ'] == 'pdf' else 'Foto'}, {bereich})")
        seite += n
    return zeilen


def erzeuge_bewirtung(*, anlagen: list[dict] | None = None, **angaben) -> bytes:
    """Bewirtungsbeleg als PDF: Seite 1 der Eigenbeleg (siehe `_bewirtung_eigenbeleg`), danach die Anlagen.

    `anlagen`: [{"typ": "jpg"|"png"|"pdf", "pfad", "art", "art_text", "seiten"}] – Fotos in der aufbereiteten Fassung, PDFs
    unverändert. Jede Anlagenseite trägt oben „Anlage n zu Bewirtungsbeleg …“, der Eigenbeleg nennt alle Anlagen mit
    Seitenzahlen: Eigenbeleg und Rechnung sind so digital zusammengefügt und verweisen aufeinander (BMF, Rn. 20)."""
    from pypdf import PdfReader, PdfWriter

    anlagen = anlagen or []
    start = 2
    for _ in range(3):  # Reicht der Eigenbeleg über mehr als eine Seite, verschieben sich die Seitenzahlen
        haupt = _bewirtung_eigenbeleg(anlagen_zeilen=_anlagen_zeilen(anlagen, start),
                                      mit_rechnung=any(a.get("art") == "rechnung" for a in anlagen), **angaben)
        seiten = len(PdfReader(BytesIO(haupt)).pages)
        if not anlagen or seiten + 1 == start:
            break
        start = seiten + 1
    if not anlagen:
        return haupt
    nr = angaben["b"].get("nr") or "Entwurf"
    writer = PdfWriter()
    writer.append(BytesIO(haupt))
    for i, a in enumerate(anlagen, 1):
        titel = f"Anlage {i} zu Bewirtungsbeleg {nr}: {a['art_text']}"
        if a["typ"] == "pdf":
            leser = PdfReader(str(a["pfad"]))
            for k, seite in enumerate(leser.pages, 1):
                # erst in die neue Datei übernehmen, dann stempeln (das Original bleibt unberührt)
                _anlage_stempeln(writer.add_page(seite), f"{titel} – Seite {k} von {len(leser.pages)}")
        else:
            writer.append(BytesIO(_bildseite(a["pfad"], titel, f"{nr}  |  Bewirtungsbeleg nach {BEWIRTUNG_GRUNDLAGE}",
                                             len(writer.pages) + 1)))
    writer.add_metadata({"/Title": f"Bewirtungsbeleg {nr}", "/Author": angaben.get("gastgeber") or "",
                         "/Producer": "PauschPilot"})
    puffer = BytesIO()
    writer.write(puffer)
    return puffer.getvalue()


def _bildseite(pfad, titel: str, fuss: str, seite: int) -> bytes:
    """Eine A4-Seite mit dem aufbereiteten Foto, oben der Verweis auf den Bewirtungsbeleg."""
    from reportlab.pdfgen import canvas as rl_canvas

    puffer = BytesIO()
    c = rl_canvas.Canvas(puffer, pagesize=A4)
    breite, hoehe = A4
    c.setTitle(titel)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(TINTE)
    c.drawString(18 * mm, hoehe - 14 * mm, titel)
    c.setFont("Helvetica", 7)
    c.setFillColor(GRAU)
    c.drawString(18 * mm, 10 * mm, fuss)
    c.drawRightString(breite - 18 * mm, 10 * mm, f"Erstellt mit PauschPilot  |  Seite {seite}")
    b, h = ImageReader(str(pfad)).getSize()
    faktor = min((breite - 36 * mm) / b, (hoehe - 40 * mm) / h)
    w, hh = b * faktor, h * faktor
    x, y = (breite - w) / 2, hoehe - 20 * mm - hh
    c.drawImage(str(pfad), x, y, w, hh)
    c.setStrokeColor(LINIE)
    c.setLineWidth(0.4)
    c.rect(x, y, w, hh)
    c.showPage()
    c.save()
    return puffer.getvalue()


def _anlage_stempeln(seite, text: str) -> None:
    """Oben auf eine Seite einer PDF-Anlage: „Anlage n zu Bewirtungsbeleg …“ auf weißem Grund."""
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas as rl_canvas

    try:
        seite.transfer_rotation_to_content()  # gedrehte Seiten: Vermerk trotzdem waagerecht oben
    except Exception as fehler:  # noqa: BLE001 – im Zweifel ohne Ausrichtung stempeln
        log.warning("Drehung einer PDF-Anlage nicht übernommen, Vermerk ggf. schräg: %s", fehler)
    links, unten = float(seite.mediabox.left), float(seite.mediabox.bottom)
    rechts, oben = float(seite.mediabox.right), float(seite.mediabox.top)
    puffer = BytesIO()
    c = rl_canvas.Canvas(puffer, pagesize=(rechts, oben))
    c.setFont("Helvetica-Bold", 7.5)
    breite = c.stringWidth(text, "Helvetica-Bold", 7.5)
    c.setFillColor(colors.Color(1, 1, 1, alpha=0.88))
    c.rect(links + 3 * mm, oben - 8 * mm, breite + 4 * mm, 5 * mm, stroke=0, fill=1)
    c.setFillColor(TINTE)
    c.drawString(links + 5 * mm, oben - 6.4 * mm, text)
    c.save()
    puffer.seek(0)
    seite.merge_page(PdfReader(puffer).pages[0])


def _bewirtung_eigenbeleg(*, b: dict, e: dict, logo=None, gastgeber: str = "", benutzername: str = "",
                          unterschrift: bytes | None = None, mitarbeiter: bool = False, pruefer: dict | None = None,
                          vorschau: bool = False, anlagen_zeilen: list[str] | None = None,
                          mit_rechnung: bool = False, reise: str = "") -> bytes:
    """Seite 1: Bewirtungsbeleg (Eigenbeleg). `b` ist die Zeile aus der Tabelle `bewirtungen`.

    `unterschrift`: hinterlegte Unterschrift der bewirtenden Person (PNG) oder None. Bei Belegen von Mitarbeitern
    kommt ein zweites Feld für die Freigabe dazu; `pruefer` = {"name", "benutzername", "am", "unterschrift"}.
    Der Vermerk mit Zeitpunkten ist die elektronische Unterschrift bzw. Genehmigung (BMF 19.11.2025, Rn. 19, 22)."""
    from . import bewirtung as bw

    puffer = BytesIO()
    nr = b.get("nr") or "Entwurf"
    waehrung = b.get("waehrung") or "EUR"

    def seite(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GRAU)
        canvas.drawString(18 * mm, 10 * mm, f"{nr}  |  Bewirtungsbeleg nach {BEWIRTUNG_GRUNDLAGE}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Erstellt mit PauschPilot  |  Seite {doc.page}")
        if vorschau:
            canvas.setFont("Helvetica-Bold", 54)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.15, alpha=0.12))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "VORSCHAU")
        canvas.restoreState()

    stil_h2 = ParagraphStyle("h2_firma", parent=S["h2"], textColor=colors.HexColor(farben.pdf_ueberschrift(e)))
    doc = SimpleDocTemplate(puffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Bewirtungsbeleg {nr}", author=gastgeber or "")
    breite = A4[0] - 36 * mm
    teile = []

    links = [Paragraph("Bewirtungsbeleg", S["titel"]),
             Paragraph("Eigenbeleg über eine geschäftliche Bewirtung", S["unter"])]
    rechts = Paragraph(
        f"<b>{escape(nr)}</b><br/>Tag der Bewirtung: {datum(b['tag'])}<br/>PDF erstellt: {datetime.now():%d.%m.%Y %H:%M}"
        + ("<br/><font color='#B5482E'><b>Vorschau – nicht gültig</b></font>" if vorschau else ""),
        S["kopf_r"],
    )
    logo_bild = _logo(logo)
    if logo_bild is not None:
        rechts = [logo_bild, Spacer(1, 4 * mm), rechts]
    kopf = Table([[links, rechts]], colWidths=[breite * 0.6, breite * 0.4])
    kopf.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    teile += [kopf, Spacer(1, 6)]

    ort = " ".join(x for x in (e.get("firma_plz"), e.get("firma_ort")) if x)
    adresse = ", ".join(x for x in (e.get("firma_strasse"), ort, e.get("firma_land")) if x)
    adresse = adresse or (e.get("anschrift") or "").replace("\n", ", ")
    firma = [f"<b>{escape(e['firma'])}</b>"] if e.get("firma") else []
    if adresse:
        firma.append(escape(adresse))
    if firma:
        teile.append(Paragraph("<br/>".join(firma), S["text"]))

    # Angaben nach § 4 Abs. 5 Satz 1 Nr. 2 EStG: Ort, Tag, Teilnehmer, Anlass, Höhe
    # Ohne „mit dem Folgenden zusammenhalten“: Sonst rutscht eine Tabelle, die nicht mehr auf die erste Seite passt,
    # samt Überschrift ganz auf die zweite. Die Überschrift steht oben auf Seite 1, darunter ist immer Platz.
    teile.append(Paragraph("Angaben zur Bewirtung", ParagraphStyle("h2_angaben", parent=stil_h2, keepWithNext=0)))
    personen = bw.teilnehmer(b)
    # Eine Tabellenzeile je Person: Eine lange Gästeliste läuft so über mehrere Seiten. In einer einzigen Zelle
    # wäre sie ab etwa 60 Personen höher als eine Seite, und das PDF ließe sich nicht erstellen.
    gaeste = [f"{i}. {t['name']}" + (f", {t['firma']}" if t["firma"] else "") for i, t in enumerate(personen, 1)]
    betraege = [["Rechnungsbetrag", bw.geld(b["betrag"], waehrung)]]
    if b.get("trinkgeld"):
        nachweis = bw.NACHWEISE.get(b.get("trinkgeld_nachweis") or "", "")
        betraege.append([f"Trinkgeld ({nachweis})" if nachweis else "Trinkgeld", bw.geld(b["trinkgeld"], waehrung)])
        betraege.append(["Gesamtbetrag", bw.geld(bw.gesamt(b), waehrung)])
    if waehrung != "EUR":
        betraege.append(["Gesamtbetrag in Euro", euro(bw.gesamt_eur(b))])
    hoehe = Table([[_p(a), _p(w, "zelle_r")] for a, w in betraege], colWidths=[62 * mm, 32 * mm], hAlign="LEFT")
    stil_hoehe = [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]
    if b.get("trinkgeld"):  # Strich über dem Gesamtbetrag
        stil_hoehe.append(("LINEABOVE", (0, 2), (-1, 2), 0.5, LINIE))
    hoehe.setStyle(TableStyle(stil_hoehe))
    rechnung = (f"Nr. {b['rechnung_nr']}" if b.get("rechnung_nr") else "ohne Nummer") + (
        " – als Anlage beigefügt." if mit_rechnung else
        " – die Rechnung gehört zu diesem Beleg und wird mit ihm aufbewahrt.")
    zeilen = [
        ("Tag der Bewirtung", _p(datum(b["tag"], True), "text")),
        ("Ort der Bewirtung", _p(f"{b['lokal']}\n{b['anschrift']}\n{b['land']}", "text")),
        ("Bewirtende Person", _p(gastgeber + (" (hat teilgenommen)" if b.get("selbst_dabei") else
                                              " (hat nicht teilgenommen)"), "text")),
        ("Bewirtete Personen", _p(gaeste[0] if gaeste else "–", "text")),
        *[("", _p(gast, "text")) for gast in gaeste[1:]],  # ohne Beschriftung: gehört zur Zeile darüber
        ("Teilnehmer insgesamt", _p(f"{bw.anzahl_personen(b)} Personen" + (" einschließlich der bewirtenden Person"
                                                                           if b.get("selbst_dabei") else ""), "text")),
        ("Anlass der Bewirtung", _p(b["anlass"], "text")),
        *([("Während der Reise", _p(reise + (f" – {bw.MAHLZEITEN[b['mahlzeit']]}" if b.get("mahlzeit") in bw.MAHLZEITEN
                                             else ""), "text"))] if reise else []),
        ("Höhe der Aufwendungen", hoehe),
        ("Bezahlt", _p(bw.ZAHLARTEN.get(b.get("zahlart") or "", ""), "text")),
        ("Rechnung des Lokals", _p(rechnung, "text")),
    ]
    if anlagen_zeilen:
        zeilen.append(("Anlagen", _p("\n".join(anlagen_zeilen), "text")))
    if b.get("handschriftlich"):
        zeilen.append(("Handschriftliche Rechnung", _p("Es gab keine maschinell erstellte Rechnung. Begründung: "
                                                       + (b.get("begruendung") or ""), "text")))
    stil_label = ParagraphStyle("label", parent=S["text"], fontName="Helvetica-Bold", textColor=GRAU)
    angaben = Table([[Paragraph(escape(a), stil_label), w] for a, w in zeilen], colWidths=[42 * mm, breite - 42 * mm])
    stil_angaben = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    for i, (beschriftung, _wert) in enumerate(zeilen):
        geht_weiter = i + 1 < len(zeilen) and not zeilen[i + 1][0]  # die nächste Zeile setzt diese fort
        if beschriftung == "":
            stil_angaben.append(("TOPPADDING", (0, i), (-1, i), 0))
        if geht_weiter:
            stil_angaben.append(("BOTTOMPADDING", (0, i), (-1, i), 0))
        elif i + 1 < len(zeilen):
            stil_angaben.append(("LINEBELOW", (0, i), (-1, i), 0.3, LINIE))
    angaben.setStyle(TableStyle(stil_angaben))
    teile.append(angaben)
    teile.append(Spacer(1, 6))
    teile.append(_p("Bei Bewirtung in einem Lokal genügen auf dem Eigenbeleg Anlass und Teilnehmer, die Rechnung ist "
                    "beizufügen. Als Betriebsausgabe abziehbar sind 70 % der angemessenen Aufwendungen "
                    f"({BEWIRTUNG_GRUNDLAGE}). Alle Angaben ohne Gewähr, keine Steuerberatung.", "klein"))

    # Unterschriften: Ort und Datum wie von Hand, daneben die hinterlegte Unterschrift
    teile.append(Spacer(1, 14))
    bestaetigung = ("Ich bestätige, dass die Bewirtung geschäftlich veranlasst war und die Angaben vollständig "
                    "und richtig sind.")
    feld = breite * 0.42
    fest_am = b.get("festgeschrieben_am")
    ort_firma = (e.get("firma_ort") or "").strip()
    # Ort und Datum erst, wenn unterschrieben ist – vorher bleibt das Feld leer
    ort_datum = ", ".join(x for x in (ort_firma, datum(fest_am)) if x) if fest_am else ""
    if mitarbeiter:
        p_ort = ", ".join(x for x in (ort_firma, datum(pruefer["am"])) if x) if pruefer else ""
        oben = [_ort_und_unterschrift(ort_datum, unterschrift, feld), "",
                _ort_und_unterschrift(p_ort, (pruefer or {}).get("unterschrift"), feld)]
        unten = [f"Ort, Datum, Unterschrift {gastgeber}", "",
                 "Sachlich geprüft und freigegeben" + (f": {pruefer['name']}" if pruefer else "")]
    else:
        oben = [_p(ort_datum, "text") if ort_datum else "", "", _unterschrift_bild(unterschrift, feld) or ""]
        unten = ["Ort, Datum", "", f"Unterschrift {gastgeber}"]
    tabelle = Table([oben, [_p(x, "klein") if x else "" for x in unten]], colWidths=[feld, breite * 0.16, feld],
                    rowHeights=[18 * mm, None])
    tabelle.setStyle(TableStyle([
        ("LINEABOVE", (0, 1), (0, 1), 0.6, TINTE), ("LINEABOVE", (2, 1), (2, 1), 0.6, TINTE),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, 0), 0),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"), ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
    ]))

    # Vermerk über die elektronische Unterschrift bzw. Genehmigung
    if fest_am:
        vermerk = (f"Elektronischer Beleg, erfasst am {_zeitpunkt(b.get('erstellt'))}. Festgeschrieben und elektronisch "
                   f"unterschrieben von {gastgeber}" + (f" (Benutzer „{benutzername}“)" if benutzername else "")
                   + f" am {_zeitpunkt(fest_am)}.")
        if mitarbeiter:
            vermerk += (f" Sachlich geprüft und freigegeben von {pruefer['name']} am {_zeitpunkt(pruefer['am'])}."
                        if pruefer else " Die Freigabe steht noch aus.")
        vermerk += (" Danach lassen sich die Angaben nicht mehr ändern, nur stornieren. Jede Aktion steht im "
                    "Änderungsprotokoll von PauschPilot.")
    else:
        vermerk = "Vorschau: Der Beleg ist noch nicht festgeschrieben und damit noch nicht unterschrieben."
    kasten = Table([[_p(vermerk, "klein")]], colWidths=[breite])
    kasten.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), HELL), ("BOX", (0, 0), (-1, -1), 0.4, LINIE),
                                ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    teile.append(KeepTogether([_p(bestaetigung, "text"), tabelle, Spacer(1, 8), kasten]))

    doc.build(teile, onFirstPage=seite, onLaterPages=seite)
    return puffer.getvalue()


def stempel_storniert(quelle, ziel, storniert_am: str) -> None:
    """Legt auf jede Seite der Original-Abrechnung ein STORNIERT-Wasserzeichen.
    Der Inhalt des Originals bleibt unverändert; das Original selbst wird nicht überschrieben."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas as rl_canvas

    writer = PdfWriter(clone_from=str(quelle))
    for seite in writer.pages:
        b, h = float(seite.mediabox.width), float(seite.mediabox.height)
        puffer = BytesIO()
        c = rl_canvas.Canvas(puffer, pagesize=(b, h))
        c.saveState()
        c.setFillColor(colors.Color(0.78, 0.12, 0.1, alpha=0.18))
        c.setFont("Helvetica-Bold", 86)
        c.translate(b / 2, h / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, "STORNIERT")
        c.restoreState()
        c.setFillColor(colors.Color(0.66, 0.1, 0.08))
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(b - 18 * mm, h - 9 * mm, f"STORNIERT am {storniert_am} – nicht mehr gültig")
        c.save()
        puffer.seek(0)
        seite.merge_page(PdfReader(puffer).pages[0])
    titel = (writer.metadata or {}).get("/Title") or "Reisekostenabrechnung"
    writer.add_metadata({"/Title": f"STORNIERT – {titel}"})
    with open(ziel, "wb") as f:
        writer.write(f)
