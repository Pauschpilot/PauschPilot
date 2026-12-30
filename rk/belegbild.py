"""Fotos von Rechnungen für die Bewirtungsbelege: prüfen, Ränder erkennen, gerade ziehen, gut lesbar machen.

Alles nur mit Pillow, ohne weitere Pakete. Die Randerkennung ist bewusst einfach und schlägt nur vor:
1. Bild auf rund 360 Pixel verkleinern, Graustufen, leicht weichzeichnen.
2. Schwelle zwischen hell und dunkel nach Otsu: Das Papier ist fast immer heller als der Tisch.
3. Kleine helle Brücken wegnehmen (Öffnen), dann die größte zusammenhängende helle Fläche suchen.
4. Ecken über die äußersten Punkte (x+y und x−y). Passt die Fläche nicht zu einem Viereck, gilt das ganze Bild.
Die Ecken lassen sich danach von Hand nachziehen. Ecken werden relativ gespeichert (0 bis 1, Bild nach der
Drehung laut Kamera), damit sie für jede Auflösung gelten.

Das Original bleibt unverändert erhalten; die aufbereitete Fassung (JPEG) kommt in das PDF."""
from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageOps

MAX_DATEI = 20 * 1024 * 1024      # je Datei
MAX_PIXEL = 60_000_000           # mehr hat kein Handy; schützt vor „Bildbomben“
MAX_PDF_SEITEN = 20
ANALYSE = 360                    # Kantenlänge für die Erkennung
ZIEL = 2000                      # längste Seite der aufbereiteten Fassung, reicht für den Druck
ANSICHT = 1400                   # längste Seite der Ansicht zum Ecken-Ziehen
GANZ = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]  # oben links, oben rechts, unten rechts, unten links
DREHUNGEN = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


class BildFehler(ValueError):
    """Datei ist nicht zu gebrauchen – der Text wird so angezeigt."""


def art(daten: bytes) -> str:
    """„jpg“, „png“ oder „pdf“ nach dem Inhalt (nicht nach dem Dateinamen)."""
    if not daten:
        raise BildFehler("Die Datei ist leer.")
    if len(daten) > MAX_DATEI:
        raise BildFehler("Die Datei ist größer als 20 MB.")
    if daten[:5] == b"%PDF-":
        return "pdf"
    if daten[:3] == b"\xff\xd8\xff":
        return "jpg"
    if daten[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if daten[4:8] == b"ftyp" and daten[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
        raise BildFehler("Fotos im Format HEIC kann PauschPilot nicht lesen. Am iPhone unter Einstellungen → Kamera → "
                         "Formate „Maximale Kompatibilität“ wählen oder das Foto als JPG speichern.")
    raise BildFehler("Erlaubt sind Fotos als JPG oder PNG und PDF-Dateien.")


def laden(daten: bytes) -> Image.Image:
    """Foto als RGB-Bild, richtig herum gedreht (laut Kamera). Wirft BildFehler."""
    if art(daten) == "pdf":
        raise BildFehler("Das ist eine PDF-Datei, kein Foto.")
    try:
        Image.open(BytesIO(daten)).verify()
        bild = Image.open(BytesIO(daten))
        if bild.width * bild.height > MAX_PIXEL:
            raise BildFehler("Das Foto hat mehr als 60 Megapixel.")
        bild.load()
    except BildFehler:
        raise
    except Exception:  # noqa: BLE001 – jede Art von kaputtem Bild abfangen
        raise BildFehler("Das Foto ist beschädigt oder kein gültiges JPG oder PNG.") from None
    bild = ImageOps.exif_transpose(bild)
    if bild.mode in ("RGBA", "LA", "P"):
        rgba = bild.convert("RGBA")
        weiss = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bild = Image.alpha_composite(weiss, rgba)
    return bild.convert("RGB")


def pdf_seiten(daten: bytes) -> int:
    """Anzahl Seiten einer PDF-Anlage. Wirft BildFehler bei kaputten, verschlüsselten oder sehr langen Dateien."""
    from pypdf import PdfReader

    if art(daten) != "pdf":
        raise BildFehler("Das ist keine PDF-Datei.")
    try:
        leser = PdfReader(BytesIO(daten))
        if leser.is_encrypted:
            raise BildFehler("Die PDF-Datei ist mit einem Passwort geschützt.")
        anzahl = len(leser.pages)
        for seite in leser.pages:
            seite.mediabox  # noqa: B018 – nur prüfen, dass jede Seite lesbar ist
    except BildFehler:
        raise
    except Exception:  # noqa: BLE001
        raise BildFehler("Die PDF-Datei ist beschädigt.") from None
    if anzahl == 0:
        raise BildFehler("Die PDF-Datei hat keine Seiten.")
    if anzahl > MAX_PDF_SEITEN:
        raise BildFehler(f"Die PDF-Datei hat mehr als {MAX_PDF_SEITEN} Seiten.")
    return anzahl


def _jpeg(bild: Image.Image, qualitaet=80) -> bytes:
    puffer = BytesIO()
    bild.save(puffer, format="JPEG", quality=qualitaet, optimize=True)  # neu gespeichert: ohne Kamera- und Ortsdaten
    return puffer.getvalue()


def ansicht(bild: Image.Image) -> bytes:
    """Verkleinerte Fassung zum Anzeigen und Ecken-Ziehen."""
    klein = bild.copy()
    klein.thumbnail((ANSICHT, ANSICHT), Image.LANCZOS)
    return _jpeg(klein, 78)


def _otsu(histogramm: list[int]) -> int:
    gesamt = sum(histogramm)
    summe = sum(i * n for i, n in enumerate(histogramm))
    hinten = vorne_summe = 0
    beste, schwelle = -1.0, 127
    for i, n in enumerate(histogramm):
        hinten += n
        if hinten == 0:
            continue
        vorne = gesamt - hinten
        if vorne == 0:
            break
        vorne_summe += i * n
        m_hinten = vorne_summe / hinten
        m_vorne = (summe - vorne_summe) / vorne
        wert = hinten * vorne * (m_hinten - m_vorne) ** 2
        if wert > beste:
            beste, schwelle = wert, i
    return schwelle


def _groesste_flaeche(hell: bytes, breite: int, hoehe: int) -> list[int]:
    """Indizes der größten zusammenhängenden hellen Fläche (Nachbarn links, rechts, oben, unten)."""
    besucht = bytearray(len(hell))
    beste: list[int] = []
    for start in range(len(hell)):
        if not hell[start] or besucht[start]:
            continue
        besucht[start] = 1
        stapel, flaeche = [start], []
        while stapel:
            i = stapel.pop()
            flaeche.append(i)
            x = i % breite
            for n in ((i - 1) if x else -1, (i + 1) if x < breite - 1 else -1, i - breite, i + breite):
                if 0 <= n < len(hell) and hell[n] and not besucht[n]:
                    besucht[n] = 1
                    stapel.append(n)
        if len(flaeche) > len(beste):
            beste = flaeche
    return beste


def _flaeche_viereck(p) -> float:
    return abs(sum(p[i][0] * p[(i + 1) % 4][1] - p[(i + 1) % 4][0] * p[i][1] for i in range(4))) / 2


def ecken_erkennen(bild: Image.Image) -> tuple[list[list[float]], bool]:
    """Vorschlag für die vier Ecken des Belegs (relativ, im Uhrzeigersinn ab oben links) und ob die
    Erkennung sicher war. Unsicher: das ganze Bild."""
    klein = bild.copy()
    klein.thumbnail((ANALYSE, ANALYSE))
    grau = klein.convert("L").filter(ImageFilter.GaussianBlur(1.5))
    breite, hoehe = grau.size
    schwelle = _otsu(grau.histogram())
    maske = grau.point(lambda w: 255 if w > schwelle else 0)
    maske = maske.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))  # dünne Brücken weg
    hell = bytes(1 if w else 0 for w in maske.tobytes())
    flaeche = _groesste_flaeche(hell, breite, hoehe)
    anteil = len(flaeche) / (breite * hoehe)
    if not flaeche or anteil < 0.06:
        return [list(p) for p in GANZ], False
    summe_min = summe_max = diff_min = diff_max = None
    for i in flaeche:
        x, y = i % breite, i // breite
        s, d = x + y, x - y
        if summe_min is None or s < summe_min[0]:
            summe_min = (s, x, y)
        if summe_max is None or s > summe_max[0]:
            summe_max = (s, x, y)
        if diff_min is None or d < diff_min[0]:
            diff_min = (d, x, y)
        if diff_max is None or d > diff_max[0]:
            diff_max = (d, x, y)
    punkte = [(summe_min[1], summe_min[2]), (diff_max[1], diff_max[2]), (summe_max[1], summe_max[2]),
              (diff_min[1], diff_min[2])]
    viereck = _flaeche_viereck(punkte)
    # Füllt die helle Fläche das Viereck gut aus und lässt sie ringsum Tisch frei, ist es ein Beleg.
    # Liegt sie an drei oder vier Bildrändern breit an, ist es eher ein heller Tisch oder eine Nahaufnahme.
    teil = bytearray(len(hell))
    for i in flaeche:
        teil[i] = 1
    raender = ((sum(teil[:breite]) > 0.3 * breite) + (sum(teil[(hoehe - 1) * breite:]) > 0.3 * breite)
               + (sum(teil[0::breite]) > 0.3 * hoehe) + (sum(teil[breite - 1::breite]) > 0.3 * hoehe))
    sicher = viereck > 0 and len(flaeche) / viereck >= 0.75 and anteil <= 0.97 and raender < 3
    if not sicher:
        return [list(p) for p in GANZ], False
    # Pixelmitte; nicht nach außen schieben, sonst kommt ein dunkler Streifen Tisch mit ins Bild
    ecken = [[round(min(max((x + 0.5) / breite, 0.0), 1.0), 4), round(min(max((y + 0.5) / hoehe, 0.0), 1.0), 4)]
             for x, y in punkte]
    return ecken, True


def ecken_pruefen(wert) -> list[list[float]] | None:
    """Ecken aus dem Formular (JSON-Liste mit vier Punkten zwischen 0 und 1) oder None."""
    try:
        ecken = [[float(p[0]), float(p[1])] for p in wert]
    except (TypeError, ValueError, IndexError, KeyError, OverflowError):
        return None
    if len(ecken) != 4 or any(not (0 <= v <= 1) for p in ecken for v in p):
        return None
    return [[round(x, 4), round(y, 4)] for x, y in ecken]


def _koeffizienten(ziel, quelle) -> list[float]:
    """Acht Werte für Image.transform(PERSPECTIVE): bilden Punkte des Ergebnisses auf Punkte des Fotos ab."""
    zeilen = []
    for (x, y), (u, v) in zip(ziel, quelle):
        zeilen.append([x, y, 1, 0, 0, 0, -x * u, -y * u, u])
        zeilen.append([0, 0, 0, x, y, 1, -x * v, -y * v, v])
    n = 8
    for spalte in range(n):  # Gauß mit Pivotsuche
        pivot = max(range(spalte, n), key=lambda r: abs(zeilen[r][spalte]))
        if abs(zeilen[pivot][spalte]) < 1e-12:
            raise BildFehler("Die Ecken liegen auf einer Linie. Bitte die vier Ecken des Belegs wählen.")
        zeilen[spalte], zeilen[pivot] = zeilen[pivot], zeilen[spalte]
        for r in range(n):
            if r != spalte:
                f = zeilen[r][spalte] / zeilen[spalte][spalte]
                zeilen[r] = [a - f * b for a, b in zip(zeilen[r], zeilen[spalte])]
    return [zeilen[i][n] / zeilen[i][i] for i in range(n)]


def _abstand(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _lesbar(bild: Image.Image, farbe: bool) -> Image.Image:
    """Papier hell, Schrift dunkel, Schatten weg (Graustufen) bzw. nur etwas mehr Kontrast (Farbe)."""
    if farbe:
        ergebnis = ImageOps.autocontrast(bild, cutoff=0.5)
    else:
        grau = bild.convert("L")
        # Helligkeit des Papiers an jeder Stelle schätzen: Schrift herausfiltern, stark weichzeichnen
        klein = grau.resize((max(1, grau.width // 4), max(1, grau.height // 4)), Image.BILINEAR)
        papier = klein.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2)).resize(grau.size,
                                                                                                     Image.BILINEAR)
        ergebnis = ImageChops.invert(ImageChops.subtract(papier, grau))  # Papier wird weiß, Schatten verschwinden
        ergebnis = ImageOps.autocontrast(ergebnis, cutoff=(1, 0))
    return ergebnis.filter(ImageFilter.UnsharpMask(radius=1.5, percent=70, threshold=3))


def aufbereiten(bild: Image.Image, ecken, drehung: int = 0, farbe: bool = False) -> bytes:
    """Beleg nach den Ecken gerade ziehen, drehen (im Uhrzeigersinn) und lesbar machen. Ergebnis: JPEG."""
    breite, hoehe = bild.size
    p = [(x * breite, y * hoehe) for x, y in ecken]
    b = max(_abstand(p[0], p[1]), _abstand(p[3], p[2]))
    h = max(_abstand(p[0], p[3]), _abstand(p[1], p[2]))
    if b < 30 or h < 30:
        raise BildFehler("Der gewählte Ausschnitt ist zu klein.")
    faktor = min(1.0, ZIEL / max(b, h))
    # Vorher grob verkleinern, sonst wird die Schrift beim starken Verkleinern ausgefranst
    stufe = max(1, int(1 / faktor / 1.5))
    if stufe > 1:
        bild = bild.reduce(stufe)
        p = [(x / stufe, y / stufe) for x, y in p]
    zb, zh = max(1, round(b * faktor)), max(1, round(h * faktor))
    koeff = _koeffizienten([(0, 0), (zb, 0), (zb, zh), (0, zh)], p)
    ergebnis = bild.transform((zb, zh), Image.Transform.PERSPECTIVE, koeff, Image.BICUBIC, fillcolor="white")
    if drehung in DREHUNGEN:
        ergebnis = ergebnis.transpose(DREHUNGEN[drehung])
    return _jpeg(_lesbar(ergebnis, farbe), 80)
