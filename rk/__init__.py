"""PauschPilot – Die clevere Abrechnung von Verpflegungspauschalen.

Copyright © 2026 Stephan Wirth (https://pauschpilot.de)
"""
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import quote

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db, entra, formate, schutz, sicherung, sitzung, sperre

VERSION = "2.1.0"
URHEBER = {"name": "Stephan Wirth", "jahr": "2026"}

# Website und Adresse für Fehlermeldungen, Wünsche und Anpassungen – nur hier ändern
KONTAKT = {"website": "https://pauschpilot.de", "website_anzeige": "pauschpilot.de", "email": "mayday@pauschpilot.de",
           "spenden": "https://buymeacoffee.com/pauschpilot.de", "spenden_anzeige": "buymeacoffee.com/pauschpilot.de"}
KONTAKT["mailto"] = (f"mailto:{KONTAKT['email']}?subject=" + quote(f"PauschPilot {VERSION}: Fehler oder Wunsch")
                     + "&body=" + quote("Worum geht es – Fehler, Wunsch oder Anpassung?\n\n"
                                        "Was hast du gemacht, und was ist passiert?\n\n"))


def instanz_kennung(name: str) -> str:
    """Kurzform des Installationsnamens für den Cookie-Namen, z. B. "Test" -> "test"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "instanz"


def create_app(daten: str | None = None) -> Flask:
    # pdf.js (rk/static/pdfjs) besteht aus JavaScript-Modulen (.mjs) und WebAssembly. Browser laden Module nur mit
    # passendem Dateityp; unter Windows kann die Registry hier Falsches liefern – darum fest eintragen.
    mimetypes.add_type("text/javascript", ".mjs")
    mimetypes.add_type("application/wasm", ".wasm")
    app = Flask(__name__)
    app.config["DATEN"] = daten or os.environ.get("RK_DATEN", "/data")
    app.config["PASSWORT"] = os.environ.get("RK_PASSWORT", "")
    # Optional: Name einer zusätzlichen Installation, z. B. "Test". Dann zeigt PauschPilot oben ein Band, und die
    # Anmeldung bekommt einen eigenen Cookie – so kommen sich zwei Installationen unter derselben Adresse
    # (nur anderer Port) im Browser nicht in die Quere.
    app.config["INSTANZ"] = os.environ.get("RK_INSTANZ", "").strip()[:40]
    # Optional: Betrieb nur über HTTPS (hinter einem Reverse Proxy). Dann geht das Anmelde-Cookie nur über
    # verschlüsselte Verbindungen und heißt „__Host-…“ (gilt nur für genau diese Adresse).
    app.config["HTTPS"] = os.environ.get("RK_HTTPS", "").strip().lower() in ("1", "ja", "true", "yes")
    # Eigener Cookie-Name statt „session“ – sonst überschreiben sich andere Programme auf demselben Server
    name = "pauschpilot" + ("-" + instanz_kennung(app.config["INSTANZ"]) if app.config["INSTANZ"] else "")
    app.config["SESSION_COOKIE_NAME"] = ("__Host-" if app.config["HTTPS"] else "") + name
    app.config["SESSION_COOKIE_SECURE"] = app.config["HTTPS"]
    app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
    # Betrieb auf einem einzelnen PC (Windows-App): schaltet erst start_lokal.py über rk/lokal.py ein
    app.config["LOKAL"] = False
    app.config["LOKAL_APP"] = False  # dabei als Windows-App (Setup) statt mit start_lokal.py aus dem Quellcode
    app.config["MAX_FORM_PARTS"] = 20000
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = sitzung.LEBENSDAUER
    entra.einrichten(app)  # Anmeldung mit Microsoft, nur wenn RK_ENTRA_… gesetzt sind
    app.secret_key = db.geheimschluessel(Path(app.config["DATEN"]))

    # Hinter einem Reverse Proxy: Anzahl der Proxys davor (meist 1). Erst dann gilt die Adresse aus
    # X-Forwarded-For als Adresse des Rechners – wichtig für die Sperre nach Fehlversuchen. Ohne Proxy
    # leer lassen, sonst könnte jeder eine falsche Adresse vortäuschen.
    try:
        proxys = max(0, min(int(os.environ.get("RK_PROXY", "0").strip() or 0), 5))
    except ValueError:
        proxys = 0
    if proxys:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxys, x_proto=proxys)
    app.config["PROXYS"] = proxys
    if app.config["HTTPS"] and not proxys:
        app.logger.warning("RK_HTTPS ist gesetzt, RK_PROXY nicht. Hinter einem Reverse Proxy bitte auch RK_PROXY "
                           "setzen – erst dann erkennt PauschPilot, ob eine Anfrage verschlüsselt ankam.")
    app.extensions["pauschpilot_bremse"] = sperre.Bremse()

    app.teardown_appcontext(db.schliessen)
    sicherung.aufraeumen(app)  # Reste einer unterbrochenen Wiederherstellung
    db.initialisieren(app)
    app.config["NOTFALL_RESET"] = (os.environ.get("RK_PASSWORT_ZURUECKSETZEN", "").strip().lower()
                                   in ("1", "ja", "true", "yes"))
    db.notfall_zugang(app, app.config["NOTFALL_RESET"])
    if db.startpasswort_unsicher(app.config["PASSWORT"]):
        app.logger.warning(
            "RK_PASSWORT ist leer, bekannt oder kürzer als %s Zeichen. Konten ohne eigenes Passwort (beim ersten "
            "Start „admin“) können sich so nicht anmelden. Bitte in der docker-compose.yml ein eigenes Startpasswort "
            "eintragen und das Projekt neu starten.", db.STARTPASSWORT_MIN)

    app.jinja_env.filters["euro"] = formate.euro
    app.jinja_env.filters["euro_ganz"] = formate.euro_ganz
    app.jinja_env.filters["datum"] = formate.datum
    app.jinja_env.filters["zeit"] = formate.zeit
    app.jinja_env.filters["stunden"] = formate.stunden
    app.jinja_env.filters["zahl"] = formate.zahl_de
    app.jinja_env.filters["eingabe"] = formate.zahl_eingabe
    app.jinja_env.filters["zeitraum"] = formate.zeitraum
    app.jinja_env.globals["VERSION"] = VERSION
    app.jinja_env.globals["URHEBER"] = URHEBER
    app.jinja_env.globals["KONTAKT"] = KONTAKT
    app.jinja_env.globals["INSTANZ"] = app.config["INSTANZ"]
    app.jinja_env.globals["LOKAL"] = False
    app.jinja_env.globals["LOKAL_APP"] = False
    app.jinja_env.globals["entra_aktiv"] = entra.aktiv
    app.jinja_env.globals["NOTFALL_RESET"] = app.config["NOTFALL_RESET"]

    sicherung.einrichten(app)  # zählt laufende Anfragen, Wartungsseite während einer Wiederherstellung
    schutz.einrichten(app)  # vor den Routen: Prüfzeichen gegen fremde Anfragen, Sicherheits-Header
    from .views import bp
    app.register_blueprint(bp)
    return app


def server_optionen(app: Flask) -> dict:
    """Einstellungen für den Webserver Waitress (run.py) – eigene Funktion, damit die Tests genau sie prüfen."""
    return {
        "threads": 4,
        # Waitress begrenzt Anfragen selbst auf 1 GB – etwas Luft für das Einspielen großer Sicherungen
        "max_request_body_size": sicherung.MAX_UPLOAD + 16 * sicherung.MB,
        # Waitress löscht X-Forwarded-… sonst selbst, bevor ProxyFix sie sieht – dann wirkt RK_PROXY nicht
        # (kein HTTPS erkannt, alle Anmeldungen mit der Adresse des Proxys). Mit RK_PROXY entscheidet allein
        # ProxyFix (oben), welchen Angaben geglaubt wird; ohne RK_PROXY löscht Waitress sie weiter.
        "clear_untrusted_proxy_headers": not app.config["PROXYS"],
    }
