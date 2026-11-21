"""PauschPilot – Die clevere Abrechnung von Verpflegungspauschalen.

Copyright © 2026 Stephan Wirth (https://pauschpilot.de)
"""
import os
from pathlib import Path
from urllib.parse import quote

from flask import Flask

from . import db, formate

VERSION = "1.15.0"
URHEBER = {"name": "Stephan Wirth", "jahr": "2026"}

# Website und Adresse für Fehlermeldungen, Wünsche und Anpassungen – nur hier ändern
KONTAKT = {"website": "https://pauschpilot.de", "website_anzeige": "pauschpilot.de", "email": "mayday@pauschpilot.de",
           "spenden": "https://buymeacoffee.com/pauschpilot.de", "spenden_anzeige": "buymeacoffee.com/pauschpilot.de"}
KONTAKT["mailto"] = (f"mailto:{KONTAKT['email']}?subject=" + quote(f"PauschPilot {VERSION}: Fehler oder Wunsch")
                     + "&body=" + quote("Worum geht es – Fehler, Wunsch oder Anpassung?\n\n"
                                        "Was hast du gemacht, und was ist passiert?\n\n"))


def create_app(daten: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["DATEN"] = daten or os.environ.get("RK_DATEN", "/data")
    app.config["PASSWORT"] = os.environ.get("RK_PASSWORT", "")
    app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
    app.config["MAX_FORM_PARTS"] = 20000
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 30
    app.secret_key = db.geheimschluessel(Path(app.config["DATEN"]))

    app.teardown_appcontext(db.schliessen)
    db.initialisieren(app)
    if os.environ.get("RK_PASSWORT_ZURUECKSETZEN", "").strip().lower() in ("1", "ja", "true", "yes"):
        db.passwort_zuruecksetzen(app)

    app.jinja_env.filters["euro"] = formate.euro
    app.jinja_env.filters["euro_ganz"] = formate.euro_ganz
    app.jinja_env.filters["datum"] = formate.datum
    app.jinja_env.filters["zeit"] = formate.zeit
    app.jinja_env.filters["stunden"] = formate.stunden
    app.jinja_env.filters["zahl"] = formate.zahl_de
    app.jinja_env.filters["zeitraum"] = formate.zeitraum
    app.jinja_env.globals["VERSION"] = VERSION
    app.jinja_env.globals["URHEBER"] = URHEBER
    app.jinja_env.globals["KONTAKT"] = KONTAKT

    from .views import bp
    app.register_blueprint(bp)
    return app
