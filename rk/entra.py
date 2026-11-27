"""Anmeldung mit Microsoft Entra ID (OpenID Connect, Autorisierungscode mit PKCE) – ohne zusätzliches Paket.

Einrichten über Umgebungsvariablen (docker-compose.yml): RK_ENTRA_TENANT (Verzeichnis-ID), RK_ENTRA_CLIENT_ID
(Anwendungs-ID) und RK_ENTRA_SECRET (geheimer Clientschlüssel), optional RK_ADRESSE (öffentliche HTTPS-Adresse).
Der Schlüssel steht so weder in der Datenbank noch in Sicherungen.

Ablauf: PauschPilot schickt den Browser mit Zufallswerten (state, nonce, PKCE) zu Microsoft. Microsoft schickt ihn
mit einem Einmal-Code zurück; PauschPilot tauscht den Code direkt beim Token-Endpunkt von Microsoft (TLS-geprüfte
Verbindung, mit geheimem Schlüssel) gegen das ID-Token. Weil das Token auf diesem direkten Weg kommt, genügt nach
OpenID Connect Core 1.0, Abschnitt 3.1.3.7, die TLS-Prüfung statt der Signaturprüfung. Geprüft werden Aussteller,
Empfänger, Mandant, Gültigkeit und nonce. Nur Konten des eigenen Mandanten kommen durch; wer sich anmelden darf,
legt ein Unternehmer in PauschPilot fest (Microsoft-Adresse am Konto, keine Selbstregistrierung)."""
import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, session, url_for

GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
ADRESSE = re.compile(r"[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,63}")
ANMELDESERVER = "https://login.microsoftonline.com"
UMFANG = "openid profile email"
GUELTIG_SEKUNDEN = 600   # so lange darf die Anmeldung bei Microsoft dauern
SPIELRAUM = 300          # erlaubte Abweichung der Uhrzeit zwischen Server und Microsoft
NICHT_BESTAETIGT = "Die Antwort von Microsoft ließ sich nicht bestätigen. Bitte versuch es noch einmal."


class Fehler(Exception):
    """Anmeldung mit Microsoft nicht möglich; der Text ist für die Meldung auf der Anmeldeseite."""


def einrichten(app) -> None:
    tenant = os.environ.get("RK_ENTRA_TENANT", "").strip()
    client = os.environ.get("RK_ENTRA_CLIENT_ID", "").strip()
    geheim = os.environ.get("RK_ENTRA_SECRET", "").strip()
    adresse = os.environ.get("RK_ADRESSE", "").strip().rstrip("/")
    app.config["ENTRA"] = None
    if not (tenant or client or geheim):
        return
    if not (GUID.fullmatch(tenant) and GUID.fullmatch(client) and geheim):
        app.logger.warning(
            "Anmeldung mit Microsoft ist nicht aktiv: RK_ENTRA_TENANT (Verzeichnis-ID) und RK_ENTRA_CLIENT_ID "
            "(Anwendungs-ID) müssen IDs der Form 1234abcd-12ab-34cd-56ef-1234567890ab sein, RK_ENTRA_SECRET der "
            "Wert des geheimen Clientschlüssels.")
        return
    if adresse and not (adresse.startswith("https://") or adresse.startswith("http://localhost")):
        app.logger.warning("RK_ADRESSE muss mit https:// beginnen – Microsoft leitet nur dorthin zurück. "
                           "Die Angabe wird ignoriert.")
        adresse = ""
    app.config["ENTRA"] = {"tenant": tenant.lower(), "client": client.lower(), "geheim": geheim, "adresse": adresse}


def aktiv() -> bool:
    return bool(current_app.config.get("ENTRA"))


def _einstellung() -> dict:
    return current_app.config["ENTRA"]


def ruecksprung() -> str:
    """Umleitungs-URI – genau so muss sie in der App-Registrierung bei Microsoft stehen."""
    adresse = _einstellung()["adresse"]
    if adresse:
        return adresse + url_for("rk.microsoft_zurueck")
    return url_for("rk.microsoft_zurueck", _external=True, _scheme="https")


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def start_adresse(weiter: str) -> str:
    """Adresse bei Microsoft, zu der der Browser zum Anmelden geht. Merkt sich die Zufallswerte in der Sitzung."""
    k = _einstellung()
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    session["ms_anmeldung"] = {"state": state, "nonce": nonce, "verifier": verifier, "weiter": weiter,
                               "zeit": int(time.time())}
    parameter = {"client_id": k["client"], "response_type": "code", "redirect_uri": ruecksprung(),
                 "response_mode": "query", "scope": UMFANG, "state": state, "nonce": nonce,
                 "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
                 "code_challenge_method": "S256", "prompt": "select_account"}
    return f"{ANMELDESERVER}/{k['tenant']}/oauth2/v2.0/authorize?" + urllib.parse.urlencode(parameter)


def _kurz(text) -> str:
    return "".join(z if z.isprintable() else "?" for z in str(text or ""))[:300]


def _gleich(a, b) -> bool:
    return hmac.compare_digest(str(a or "").encode(), str(b or "").encode())


def abschliessen(args) -> dict:
    """Prüft die Rückkehr von Microsoft. Liefert Objekt-ID, Adressen und Anzeigeadresse des Kontos und das Ziel."""
    vorgang = session.pop("ms_anmeldung", None)
    if args.get("error"):
        current_app.logger.warning("Microsoft-Anmeldung nicht bestätigt: %s – %s", _kurz(args.get("error")),
                                   _kurz(args.get("error_description")))
        if args.get("error") == "access_denied":
            raise Fehler("Die Anmeldung mit Microsoft wurde abgebrochen.")
        raise Fehler(f"Microsoft hat die Anmeldung nicht bestätigt ({_kurz(args.get('error'))[:60]}). "
                     "Ist PauschPilot für dein Konto bei Microsoft freigegeben?")
    if not isinstance(vorgang, dict) or not _gleich(vorgang.get("state"), args.get("state")) \
            or time.time() - vorgang.get("zeit", 0) > GUELTIG_SEKUNDEN:
        raise Fehler("Die Anmeldung mit Microsoft ist abgelaufen oder wurde in einem anderen Fenster begonnen. "
                     "Bitte versuch es noch einmal.")
    code = args.get("code", "")
    if not code:
        raise Fehler(NICHT_BESTAETIGT)
    antwort = _token_holen(code, vorgang["verifier"])
    angaben = _id_token_pruefen(antwort.get("id_token", ""), vorgang["nonce"])
    angaben["weiter"] = vorgang.get("weiter") or "/"
    return angaben


def _token_holen(code: str, verifier: str) -> dict:
    """Tauscht den Einmal-Code direkt bei Microsoft gegen die Tokens."""
    k = _einstellung()
    daten = urllib.parse.urlencode({"client_id": k["client"], "client_secret": k["geheim"],
                                    "grant_type": "authorization_code", "code": code, "redirect_uri": ruecksprung(),
                                    "code_verifier": verifier, "scope": UMFANG}).encode()
    anfrage = urllib.request.Request(f"{ANMELDESERVER}/{k['tenant']}/oauth2/v2.0/token", data=daten, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded",
                                              "Accept": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=15) as r:
            antwort = json.loads(r.read(1_000_000))
    except urllib.error.HTTPError as err:
        try:
            inhalt = json.loads(err.read(100_000))
        except ValueError:
            inhalt = {}
        current_app.logger.warning("Microsoft-Anmeldung: Token abgelehnt (%s): %s", err.code,
                                   _kurz(inhalt.get("error_description") or inhalt.get("error")))
        if inhalt.get("error") == "invalid_client":
            raise Fehler("Die Anmeldung mit Microsoft ist auf diesem Server falsch eingerichtet: Der geheime "
                         "Clientschlüssel (RK_ENTRA_SECRET) stimmt nicht oder ist abgelaufen.") from None
        raise Fehler(NICHT_BESTAETIGT) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
        current_app.logger.warning("Microsoft-Anmeldung: Anmeldeserver nicht erreichbar: %s", _kurz(err))
        raise Fehler("Microsoft ist gerade nicht erreichbar. Bitte versuch es gleich noch einmal.") from None
    if not isinstance(antwort, dict):
        raise Fehler(NICHT_BESTAETIGT)
    return antwort


def _teil(text: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))


def _id_token_pruefen(token: str, nonce: str) -> dict:
    k = _einstellung()
    try:
        _kopf, inhalt, _signatur = str(token).split(".")
        angaben = _teil(inhalt)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        angaben = None
    if not isinstance(angaben, dict):
        current_app.logger.warning("Microsoft-Anmeldung: ID-Token fehlt oder ist unlesbar")
        raise Fehler(NICHT_BESTAETIGT)
    jetzt = time.time()
    exp, iat, aud = angaben.get("exp"), angaben.get("iat"), angaben.get("aud")
    pruefungen = {
        "Aussteller": str(angaben.get("iss", "")).lower() == f"{ANMELDESERVER}/{k['tenant']}/v2.0",
        "Empfänger": (aud.lower() == k["client"]) if isinstance(aud, str)
        else isinstance(aud, list) and k["client"] in [str(a).lower() for a in aud],
        "Mandant": str(angaben.get("tid", "")).lower() == k["tenant"],
        "Ablauf (Uhrzeit des Servers prüfen)": isinstance(exp, (int, float)) and exp + SPIELRAUM > jetzt,
        "Ausstellungszeit (Uhrzeit des Servers prüfen)": isinstance(iat, (int, float)) and iat - SPIELRAUM < jetzt,
        "nonce": _gleich(angaben.get("nonce"), nonce),
        "Objekt-ID": bool(angaben.get("oid")),
    }
    for was, ok in pruefungen.items():
        if not ok:
            current_app.logger.warning("Microsoft-Anmeldung: ID-Token abgelehnt – %s stimmt nicht", was)
            raise Fehler(NICHT_BESTAETIGT)
    adressen = [str(angaben.get(f) or "").strip().lower() for f in ("preferred_username", "email", "upn")]
    adressen = [a for a in dict.fromkeys(adressen) if a]
    return {"oid": str(angaben["oid"]).lower(), "adressen": adressen,
            "anzeige": adressen[0] if adressen else "(ohne Adresse)"}
