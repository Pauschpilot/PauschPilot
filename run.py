"""Startet PauschPilot (im Container: python run.py)."""
import os

from waitress import serve

from rk import create_app, sicherung

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"PauschPilot läuft auf Port {port}", flush=True)
    # Waitress begrenzt Anfragen selbst auf 1 GB – etwas Luft für das Einspielen großer Sicherungen
    serve(app, host="0.0.0.0", port=port, threads=4, max_request_body_size=sicherung.MAX_UPLOAD + 16 * sicherung.MB)
