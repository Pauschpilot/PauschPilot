"""PDF-Abrechnung (Eigenbeleg) mit ReportLab."""
from datetime import datetime, timedelta
from io import BytesIO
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
                         spaceBefore=10, spaceAfter=4),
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
    except Exception:  # noqa: BLE001 – defektes Logo soll die Abrechnung nicht verhindern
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
    except Exception:  # noqa: BLE001 – im Zweifel das Logo unverändert nehmen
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
    except Exception:  # noqa: BLE001 – eine defekte Unterschrift soll die Abrechnung nicht verhindern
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
            _p(f"{d['ziel']} ({d['land']})\n{d['anlass']}" + (f" – {d['kunde']}" if d.get("kunde") else "")),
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
        daten.append([datum(p["datum"]), p["beleg"], _p(p["text"]), p["konto"], p["gegenkonto"], euro(p["betrag"])])
    teile.append(_tabelle(daten, [20 * mm, 22 * mm, breite - 108 * mm, 16 * mm, 22 * mm, 28 * mm], 3))

    # Einzelnachweis
    teile.append(Paragraph("Einzelnachweis je Reise", stil_h2))
    for x in reisen:
        d, erg = x["daten"], x["ergebnis"]
        block = [Paragraph(f"{escape(d['nr'])}  {escape(d['ziel'])} – {escape(d['anlass'])}", S["h3"])]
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
                          euro(t["brutto"]), mahlzeiten(t) or "–", euro(-t["kuerzung"]) if t["kuerzung"] else "–",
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
