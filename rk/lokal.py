"""Betrieb auf einem einzelnen PC – ohne Server und ohne Docker (Windows-Paket, gestartet über start_lokal.py).

* PauschPilot hört dann nur auf 127.0.0.1 und ist nicht im Netzwerk erreichbar. Zusätzlich nimmt es nur Anfragen an,
  die genau an 127.0.0.1:<port> oder localhost:<port> gerichtet sind. So kann auch eine fremde Webseite, die sich
  mit einem Trick als „127.0.0.1“ ausgibt, PauschPilot nicht aus dem Browser heraus erreichen.
* Ein Startpasswort gibt es nicht. Beim Start öffnet sich der Browser mit einem einmaligen Link (/start/<schlüssel>).
  Hat das Konto „admin“ noch kein eigenes Passwort – beim ersten Start oder nach „Passwort zurücksetzen“ –, legst du
  es dort fest. Der Schlüssel entsteht bei jedem Start neu und gilt nur, solange PauschPilot läuft.
* Das Anmelde-Cookie hat einen eigenen Namen. So kommt es einer anderen PauschPilot-Installation, die im selben
  Browser unter 127.0.0.1 mit anderem Port läuft, nicht in die Quere.
"""
import hmac
import secrets

NAMEN = ("127.0.0.1", "localhost")
COOKIE = "pauschpilot-lokal"


class NurDieserPC:
    """WSGI-Hülle: lehnt jede Anfrage ab, deren Host-Angabe nicht 127.0.0.1:<port> oder localhost:<port> ist."""

    def __init__(self, anwendung, port: int):
        self.anwendung = anwendung
        self.port = port
        self.erlaubt = {f"{name}:{port}" for name in NAMEN}

    def __call__(self, environ, start_response):
        if (environ.get("HTTP_HOST") or "").strip().lower() not in self.erlaubt:
            text = (f"PauschPilot ist nur an diesem PC erreichbar: http://127.0.0.1:{self.port}\n").encode("utf-8")
            start_response("400 Bad Request", [("Content-Type", "text/plain; charset=utf-8"),
                                               ("Content-Length", str(len(text)))])
            return [text]
        return self.anwendung(environ, start_response)


def einrichten(app, port: int) -> str:
    """Schaltet den Betrieb auf diesem PC ein und liefert den Schlüssel für den Start-Link."""
    schluessel = secrets.token_urlsafe(32)
    app.config["LOKAL"] = True
    app.config["START_SCHLUESSEL"] = schluessel
    app.config["SESSION_COOKIE_NAME"] = COOKIE
    app.jinja_env.globals["LOKAL"] = True
    app.wsgi_app = NurDieserPC(app.wsgi_app, port)
    return schluessel


def schluessel_stimmt(app, schluessel) -> bool:
    erwartet = app.config.get("START_SCHLUESSEL") or ""
    return (bool(erwartet) and isinstance(schluessel, str)
            and hmac.compare_digest(erwartet.encode("utf-8"), schluessel.encode("utf-8")))
