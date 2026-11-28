"""Startet PauschPilot (im Container: python run.py)."""
import os

from waitress import serve

from rk import create_app, server_optionen

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"PauschPilot läuft auf Port {port}", flush=True)
    serve(app, host="0.0.0.0", port=port, **server_optionen(app))
