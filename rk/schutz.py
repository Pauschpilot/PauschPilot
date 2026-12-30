"""Schutz vor Anfragen, die fremde Seiten im Namen angemeldeter Personen auslösen (CSRF), und
Sicherheits-Header für jede Antwort.

* Jedes Formular, das etwas ändert (POST), trägt ein geheimes Prüfzeichen aus der Sitzung: `{{ csrf_feld() }}`.
  Skripte schicken es im Header „X-CSRF-Token“ mit (Wert aus `<meta name="csrf-token">`). Fehlt es oder stimmt es
  nicht, lehnt PauschPilot die Anfrage ab – auch die Anmeldung, damit niemand jemanden in ein fremdes Konto einloggt.
* Zusätzlich melden moderne Browser mit „Sec-Fetch-Site“, woher eine Anfrage kommt. Kommt sie nicht von PauschPilot
  selbst, wird sie abgelehnt. Das gilt auch für einen anderen Dienst auf derselben Adresse mit anderem Port.
* Seiten bekommen eine Content-Security-Policy: nur eigene Skripte aus /static, keine fremden Ressourcen, und keine
  fremde Seite darf PauschPilot einbetten. Deshalb stehen in den Vorlagen keine Skripte und keine onclick-Attribute.
"""
import hmac
import secrets

from flask import current_app, jsonify, render_template, request, session
from markupsafe import Markup

FELD = "csrf"
HEADER = "X-CSRF-Token"
SICHERE_METHODEN = {"GET", "HEAD", "OPTIONS"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'")
# Seiten mit Texterkennung (Bewirtungsbeleg): Der Rechenkern von Tesseract.js ist WebAssembly. 'wasm-unsafe-eval'
# erlaubt nur das Übersetzen von WebAssembly, kein eval() für JavaScript. Die Erkennung läuft in einem Worker aus
# /static/ocr; manche Browser wenden die Regeln der Seite auch dort an.
CSP_TEXTERKENNUNG = CSP.replace("script-src 'self';", "script-src 'self' 'wasm-unsafe-eval';")


def token() -> str:
    """Prüfzeichen dieser Sitzung (wird beim ersten Mal angelegt)."""
    wert = session.get(FELD)
    if not wert:
        wert = session[FELD] = secrets.token_urlsafe(32)
    return wert


def csrf_feld() -> Markup:
    """Verstecktes Feld für jedes Formular mit method="post"."""
    return Markup('<input type="hidden" name="{}" value="{}">').format(FELD, token())


HTTPS_TEXT = ("PauschPilot ist auf HTTPS eingestellt (RK_HTTPS). Ruf es bitte über die https://-Adresse auf – "
              "über http:// ist keine Anmeldung möglich, weil der Browser das Anmelde-Cookie dort nicht annimmt.")


def ueber_http() -> bool:
    """Kommt die Anfrage laut Browser von einer http://-Seite? (Origin, ersatzweise Referer)"""
    return (request.headers.get("Origin") or request.headers.get("Referer") or "").startswith("http://")


def https_hinweis() -> str:
    """Hinweis für die Anmeldeseite, wenn PauschPilot sicher weiß, dass sie über http:// aufgerufen wurde
    (nur hinter einem Proxy mit RK_PROXY erkennbar)."""
    if current_app.config.get("HTTPS") and current_app.config.get("PROXYS") and not request.is_secure:
        return HTTPS_TEXT
    return ""


def _abgelehnt(grund: str, titel="Bitte Seite neu laden",
               text="Die Seite war zu lange geöffnet, oder die Anfrage kam nicht von PauschPilot. "
                    "Bitte lade die Seite neu und versuch es noch einmal."):
    current_app.logger.warning("Anfrage abgelehnt (%s): %s %s", grund, request.method, request.path)
    if request.path.startswith("/api/") or request.headers.get("Sec-Fetch-Mode") in ("cors", "same-origin", "no-cors"):
        return jsonify({"ok": False, "fehler": [text]}), 400
    return render_template("fehler.html", titel=titel, text=text), 400


def pruefen():
    """Vor jeder Anfrage: Ändernde Anfragen brauchen das Prüfzeichen und dürfen nicht von fremden Seiten kommen."""
    if request.method in SICHERE_METHODEN:
        return None
    herkunft = request.headers.get("Sec-Fetch-Site")
    if herkunft and herkunft not in ("same-origin", "none"):
        return _abgelehnt(f"Herkunft {herkunft}")
    if current_app.config.get("HTTPS") and ueber_http():
        return _abgelehnt("http trotz RK_HTTPS", "Bitte über HTTPS aufrufen", HTTPS_TEXT)
    erwartet = session.get(FELD) or ""
    if not erwartet:  # ohne Sitzung gleich ablehnen – das Formular (und eine hochgeladene Datei) gar nicht erst lesen
        return _abgelehnt("Prüfzeichen fehlt oder stimmt nicht")
    gesendet = request.headers.get(HEADER) or request.form.get(FELD, "")
    if not gesendet or not hmac.compare_digest(erwartet, gesendet):
        return _abgelehnt("Prüfzeichen fehlt oder stimmt nicht")
    return None


def header(antwort):
    """Sicherheits-Header für jede Antwort; was eine Route selbst setzt (z. B. /logo), bleibt."""
    h = antwort.headers
    if antwort.mimetype == "text/html":
        h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "same-origin")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    if current_app.config.get("HTTPS") and request.is_secure:
        # Browser merken sich ein Jahr lang: diese Adresse nur noch über HTTPS (RK_HTTPS)
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return antwort


def einrichten(app) -> None:
    """Muss vor den Routen eingerichtet werden, damit die Prüfung vor allem anderen läuft."""
    app.before_request(pruefen)
    app.after_request(header)
    app.jinja_env.globals["csrf_feld"] = csrf_feld
    app.jinja_env.globals["csrf_token"] = token
    app.jinja_env.globals["https_hinweis"] = https_hinweis
