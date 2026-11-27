"""Zwei-Faktor-Anmeldung mit Einmalcodes aus einer Authenticator-App (TOTP nach RFC 6238).

Ohne Zusatzpaket: Die Codes rechnet die Python-Standardbibliothek aus, den QR-Code zeichnet ReportLab.
Funktioniert mit allen gängigen Apps (z. B. Google oder Microsoft Authenticator, Aegis, 2FAS,
Passwortmanager mit Einmalcodes). Wichtig ist nur, dass die Uhr des Servers stimmt."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

SCHRITT = 30        # Sekunden je Code
STELLEN = 6
TOLERANZ = 1        # ein Zeitschritt davor und danach gilt auch (Uhren gehen selten genau gleich)
CODE_ZEICHEN = "abcdefghjkmnpqrstuvwxyz23456789"  # ohne leicht verwechselbare Zeichen (i, l, o, 0, 1)
ANZAHL_CODES = 10
MAX_FEHLER = 5      # danach ist die Code-Eingabe für das Konto kurz gesperrt
SPERRE_MINUTEN = 5


def neues_geheimnis() -> str:
    """160 Bit Zufall, Base32 – so erwartet es jede Authenticator-App."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _schluessel(geheimnis: str) -> bytes:
    text = geheimnis.strip().replace(" ", "").upper()
    return base64.b32decode(text + "=" * (-len(text) % 8))


def schritt_jetzt(zeitpunkt: float | None = None) -> int:
    return int((time.time() if zeitpunkt is None else zeitpunkt) // SCHRITT)


def code_fuer(geheimnis: str, schritt: int) -> str:
    """Einmalcode für einen Zeitschritt (HOTP mit SHA-1, wie RFC 6238 und alle Apps)."""
    digest = hmac.new(_schluessel(geheimnis), struct.pack(">Q", schritt), hashlib.sha1).digest()
    versatz = digest[-1] & 0x0F
    zahl = struct.unpack(">I", digest[versatz:versatz + 4])[0] & 0x7FFFFFFF
    return str(zahl % 10 ** STELLEN).zfill(STELLEN)


def bereinigt(eingabe: str) -> str:
    """Leerzeichen und Bindestriche weg, klein geschrieben – so darf man Codes abtippen."""
    return "".join(z for z in (eingabe or "").lower() if z not in " -\t")


def ist_einmalcode(eingabe: str) -> bool:
    text = bereinigt(eingabe)
    return len(text) == STELLEN and text.isdigit()


def pruefe_code(geheimnis: str, eingabe: str, letzter_schritt: int = 0, zeitpunkt: float | None = None) -> int | None:
    """Gibt den Zeitschritt des passenden Codes zurück oder None.

    Ein Code gilt nur einmal: Zeitschritte bis einschließlich `letzter_schritt` werden abgelehnt."""
    if not geheimnis or not ist_einmalcode(eingabe):
        return None
    text = bereinigt(eingabe)
    jetzt = schritt_jetzt(zeitpunkt)
    for schritt in range(jetzt - TOLERANZ, jetzt + TOLERANZ + 1):
        if schritt > (letzter_schritt or 0) and hmac.compare_digest(code_fuer(geheimnis, schritt), text):
            return schritt
    return None


def neue_wiederherstellungscodes() -> list[str]:
    """Zehn Codes für den Notfall (Handy verloren), z. B. „k7pqm-x3wte“. Jeder gilt einmal."""
    codes = []
    for _ in range(ANZAHL_CODES):
        roh = "".join(secrets.choice(CODE_ZEICHEN) for _ in range(10))
        codes.append(f"{roh[:5]}-{roh[5:]}")
    return codes


def code_hash(code: str) -> str:
    return hashlib.sha256(bereinigt(code).encode("ascii", "ignore")).hexdigest()


def pruefe_wiederherstellung(eingabe: str, hashes: list[str]) -> int | None:
    """Position des passenden Wiederherstellungscodes in `hashes` oder None."""
    text = bereinigt(eingabe)
    if len(text) != 10:
        return None
    gesucht = code_hash(text)
    treffer = None
    for i, h in enumerate(hashes):
        if hmac.compare_digest(h, gesucht):
            treffer = i
    return treffer


def otpauth_adresse(geheimnis: str, konto: str, aussteller: str) -> str:
    """Inhalt des QR-Codes für die Authenticator-App."""
    return (f"otpauth://totp/{quote(aussteller, safe='')}:{quote(konto, safe='')}?secret={geheimnis}"
            f"&issuer={quote(aussteller, safe='')}&algorithm=SHA1&digits={STELLEN}&period={SCHRITT}")


def geheimnis_lesbar(geheimnis: str) -> str:
    """Zum Abtippen in Vierergruppen, z. B. „ABCD EFGH …“."""
    return " ".join(geheimnis[i:i + 4] for i in range(0, len(geheimnis), 4))


def qr_svg(text: str, groesse: int = 208) -> str:
    """QR-Code als eingebettetes SVG (ohne Bilddatei, ohne externe Dienste)."""
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel

    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(text)
    qr.make()
    n = qr.getModuleCount()
    rand = 4
    pfad = "".join(f"M{c + rand} {r + rand}h1v1h-1z" for r in range(n) for c in range(n) if qr.isDark(r, c))
    seite = n + 2 * rand
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {seite} {seite}" width="{groesse}" '
            f'height="{groesse}" shape-rendering="crispEdges" role="img" aria-label="QR-Code für die Authenticator-App">'
            f'<rect width="{seite}" height="{seite}" fill="#fff"/><path d="{pfad}" fill="#000"/></svg>')
