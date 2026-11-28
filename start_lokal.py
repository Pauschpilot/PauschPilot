"""Startet PauschPilot auf diesem PC – ohne Server und ohne Docker (Windows-Paket: „PauschPilot starten.bat“).

* PauschPilot ist nur an diesem PC erreichbar (Adresse 127.0.0.1), nicht im Netzwerk.
* Die Daten liegen im Benutzerordner, unter Windows in %LOCALAPPDATA%\\PauschPilot. Sie bleiben erhalten, wenn du
  den Programmordner gegen eine neue Version austauschst. Einen anderen Ordner wählt die Umgebungsvariable RK_DATEN.
* Der Browser öffnet sich von selbst. Beim ersten Start legst du dort dein Passwort fest.
* Läuft PauschPilot schon, öffnet sich nur der Browser.
* Beenden: das Fenster schließen (oder Strg+C).

Mit --passwort-zuruecksetzen („PauschPilot Passwort zuruecksetzen.bat“): Das Konto „admin“ verliert sein Passwort
und seine Zwei-Faktor-Anmeldung, und PauschPilot fragt im Browser nach einem neuen Passwort.
"""
import argparse
import json
import os
import secrets
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

HIER = Path(__file__).resolve().parent
if str(HIER) not in sys.path:
    sys.path.insert(0, str(HIER))  # das Paket rk liegt neben dieser Datei

HOST = "127.0.0.1"
ERSTER_PORT = 8091
VERSUCHE = 10  # sind 8091 bis 8100 belegt, gibt PauschPilot auf
MERKER = ".lokal.json"  # Port und Start-Schlüssel der laufenden Sitzung; gehört nicht in die Sicherung


def datenordner(umgebung=None, system: str | None = None) -> Path:
    """Ordner für Datenbank, Abrechnungen und Belege."""
    umgebung = os.environ if umgebung is None else umgebung
    system = os.name if system is None else system
    if umgebung.get("RK_DATEN", "").strip():
        return Path(umgebung["RK_DATEN"].strip())
    if system == "nt":
        basis = umgebung.get("LOCALAPPDATA", "").strip() or str(Path.home() / "AppData" / "Local")
    else:
        basis = umgebung.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(basis) / "PauschPilot"


def _ohne_proxy():
    """Verbindungen zu 127.0.0.1 nie über einen eingestellten Proxy schicken."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def laeuft_schon(daten: Path) -> str | None:
    """Läuft PauschPilot mit diesem Datenordner schon? Dann die Adresse des Start-Links, sonst None."""
    try:
        merker = json.loads((daten / MERKER).read_text(encoding="utf-8"))
        port, schluessel = int(merker["port"]), str(merker["schluessel"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    adresse = f"http://{HOST}:{port}"
    try:
        with _ohne_proxy().open(adresse + "/health", timeout=3) as antwort:
            if antwort.read(10) != b"ok":
                return None
    except OSError:
        return None
    return f"{adresse}/start/{schluessel}"


def merker_schreiben(daten: Path, port: int, schluessel: str) -> None:
    datei = daten / MERKER
    datei.write_text(json.dumps({"port": port, "schluessel": schluessel, "pid": os.getpid()}), encoding="utf-8")
    try:
        os.chmod(datei, 0o600)
    except OSError:
        pass


def merker_entfernen(daten: Path, schluessel: str) -> None:
    """Nur den eigenen Merker entfernen – nicht den einer anderen, später gestarteten Sitzung."""
    datei = daten / MERKER
    try:
        if json.loads(datei.read_text(encoding="utf-8")).get("schluessel") == schluessel:
            datei.unlink()
    except (OSError, ValueError, AttributeError):
        pass


def server_anlegen(app, erster: int = ERSTER_PORT, versuche: int = VERSUCHE):
    """Webserver auf dem ersten freien Port ab `erster`. Liefert (server, port) oder (None, None)."""
    from waitress import create_server

    from rk import sicherung
    for port in range(erster, erster + versuche):
        try:
            # Waitress begrenzt Anfragen selbst auf 1 GB – etwas Luft für das Einspielen großer Sicherungen
            server = create_server(app, host=HOST, port=port, threads=4,
                                   max_request_body_size=sicherung.MAX_UPLOAD + 16 * sicherung.MB)
        except OSError:
            continue
        return server, port
    return None, None


def vorbereiten(daten: Path) -> None:
    """Umgebung für den Betrieb auf diesem PC. Ein Startpasswort gibt es nicht: Das zufällige Passwort unten kennt
    niemand – das eigene Passwort legst du über den Start-Link im Browser fest."""
    os.environ["RK_DATEN"] = str(daten)
    os.environ["RK_PASSWORT"] = secrets.token_urlsafe(32)
    for name in ("RK_PASSWORT_ZURUECKSETZEN", "RK_PROXY", "RK_HTTPS"):
        os.environ.pop(name, None)


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(description="PauschPilot auf diesem PC starten")
    parser.add_argument("--passwort-zuruecksetzen", action="store_true",
                        help="Passwort des Kontos „admin“ neu festlegen (Passwort vergessen)")
    parser.add_argument("--ohne-browser", action="store_true", help="Browser nicht von selbst öffnen")
    args = parser.parse_args(argumente)

    daten = datenordner()
    try:
        daten.mkdir(parents=True, exist_ok=True)
    except OSError as fehler:
        print(f"\nFEHLER: Der Datenordner {daten} lässt sich nicht anlegen ({fehler}).\n")
        return 1

    link = laeuft_schon(daten)
    if link:
        if args.passwort_zuruecksetzen:
            print("\nPauschPilot läuft gerade. Bitte zuerst das PauschPilot-Fenster schließen "
                  "und dann „Passwort zurücksetzen“ noch einmal starten.\n")
            return 1
        print("PauschPilot läuft schon – der Browser öffnet sich.")
        if not args.ohne_browser:
            webbrowser.open(link)
        return 0

    vorbereiten(daten)
    from rk import VERSION, create_app, db, lokal
    app = create_app(str(daten))
    if args.passwort_zuruecksetzen:
        db.passwort_zuruecksetzen(app)
        print("\nDas Konto „admin“ ist zurückgesetzt. Im Browser legst du gleich ein neues Passwort fest.")

    server, port = server_anlegen(app)
    if server is None:
        print(f"\nFEHLER: Die Ports {ERSTER_PORT} bis {ERSTER_PORT + VERSUCHE - 1} sind alle belegt. "
              "Bitte andere Programme beenden oder den PC neu starten.\n")
        return 1
    schluessel = lokal.einrichten(app, port)
    merker_schreiben(daten, port, schluessel)
    adresse = f"http://{HOST}:{port}"
    print(f"""
  PauschPilot {VERSION} läuft – nur auf diesem PC.

  Adresse:  {adresse}
  Daten:    {daten}

  Dieses Fenster bitte offen lassen, solange du mit PauschPilot arbeitest.
  Zum Beenden einfach das Fenster schließen.
""", flush=True)
    if not args.ohne_browser:
        threading.Timer(0.5, webbrowser.open, args=(f"{adresse}/start/{schluessel}",)).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        merker_entfernen(daten, schluessel)
        server.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
