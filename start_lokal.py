"""Startet PauschPilot auf diesem PC – ohne Server und ohne Docker (Windows-App: PauschPilot.exe ruft es mit --app auf).

* PauschPilot ist nur an diesem PC erreichbar (Adresse 127.0.0.1), nicht im Netzwerk.
* Die Daten liegen im Benutzerordner, unter Windows in %LOCALAPPDATA%\\PauschPilot. Sie bleiben erhalten, wenn eine
  neue Version den Programmordner ersetzt. Einen anderen Ordner wählt die Umgebungsvariable RK_DATEN.
* Der Browser öffnet sich von selbst, über einen Start-Link mit einem bei jedem Start neuen Schlüssel. Er meldet
  das Konto „admin“ ohne Passwort an (rk/lokal.py, Seite /start/… in rk/views.py); beim allerersten Start fragt er
  nur nach dem Namen.
* Läuft PauschPilot schon, öffnet sich nur der Browser.
* Ohne --app (Start aus dem Quellcode, zum Entwickeln): Ausgaben in der Konsole, beenden mit Strg+C.

Mit --app startet PauschPilot als Windows-App (PauschPilot.exe aus dem Setup, ohne Konsolenfenster) in einem eigenen
Fenster (rk/fenster.py); Fenster schließen beendet PauschPilot. Fehlt dafür die Microsoft Edge WebView2 Runtime,
öffnet sich PauschPilot im Browser, mit Symbol an der Uhr (rk/infobereich.py) zum Beenden. Meldungen erscheinen als
kleine Windows-Fenster, die Ausgaben landen in pauschpilot.log im Datenordner.
"""
import argparse
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import traceback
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
PROTOKOLL = "pauschpilot.log"  # Windows-App: Ausgaben seit dem letzten Start (gehört nicht in die Sicherung)
SYMBOLDATEI = "PauschPilot.ico"  # Windows-App: liegt im Programmordner neben PauschPilot.exe (eine Ebene über app)
FENSTERDATEN = "Fenster"  # Windows-App: Anmeldung und Zwischenspeicher des Fensters, ebenfalls im Programmordner
WARTEN = 20  # Windows-App: so viele Sekunden wartet ein zweiter Start auf den ersten, der gerade noch startet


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
    niemand – „admin“ meldet der Start-Link an."""
    os.environ["RK_DATEN"] = str(daten)
    os.environ["RK_PASSWORT"] = secrets.token_urlsafe(32)
    for name in ("RK_PASSWORT_ZURUECKSETZEN", "RK_PROXY", "RK_HTTPS"):
        os.environ.pop(name, None)


class Konsole:
    """Ausgaben in der Konsole (Start aus dem Quellcode: python start_lokal.py)."""
    protokoll = None

    def status(self, text: str) -> None:
        print(text, flush=True)

    def hinweis(self, text: str) -> None:
        print(text, flush=True)

    def fehler(self, text: str) -> None:
        print(f"\nFEHLER: {text}\n", flush=True)

    def zeigen(self) -> bool:
        return False  # ein zweiter Start öffnet einfach den Browser

    def einzige_instanz(self, daten: Path) -> bool:
        return True

    def protokoll_beginnen(self, daten: Path) -> None:
        pass


class WindowsApp:
    """Ausgaben der Windows-App (PauschPilot.exe): kein Konsolenfenster – Hinweise, Fehler und Fragen als kleine
    Windows-Fenster, alles andere in pauschpilot.log im Datenordner."""
    KEIN_FENSTER = ("PauschPilot kann kein eigenes Fenster öffnen – vermutlich fehlt auf diesem PC die „Microsoft Edge "
                    "WebView2 Runtime“ (kostenlos von Microsoft, bei Windows 11 schon dabei).\n\n"
                    "PauschPilot öffnet sich deshalb im Browser. Zum Beenden: Rechtsklick auf das PauschPilot-Symbol "
                    "unten rechts an der Uhr → „Beenden“.")

    def __init__(self, infobereich=None, fenster=None):
        if infobereich is None:
            from rk import infobereich
        if fenster is None:
            from rk import fenster
        self.ib = infobereich
        self.fenster = fenster
        self.protokoll = None
        self.ib.scharf_darstellen()

    def status(self, text: str) -> None:
        print(text.strip("\n"), flush=True)  # landet in pauschpilot.log, sobald das Protokoll läuft

    def hinweis(self, text: str) -> None:
        self.ib.meldung(text.strip())

    def fehler(self, text: str) -> None:
        print(f"FEHLER: {text}", flush=True)
        self.ib.meldung(text.strip(), fehler=True)

    def zeigen(self) -> bool:
        """Zweiter Start: das laufende PauschPilot nach vorn holen."""
        return self.ib.zeigen_lassen()

    def einzige_instanz(self, daten: Path) -> bool:
        kennung = hashlib.sha256(str(daten).lower().encode("utf-8")).hexdigest()[:16]
        return self.ib.einzige_instanz(f"Local\\PauschPilot-{kennung}")

    def protokoll_beginnen(self, daten: Path) -> None:
        """Ab hier gehen alle Ausgaben (auch Fehlermeldungen des Webservers) in pauschpilot.log – neu bei jedem Start."""
        try:
            datei = open(daten / PROTOKOLL, "w", encoding="utf-8", errors="replace", buffering=1)
        except OSError:
            return
        sys.stdout = sys.stderr = datei
        self.protokoll = daten / PROTOKOLL
        print(f"PauschPilot gestartet am {time.strftime('%d.%m.%Y um %H:%M:%S')}", flush=True)


def auf_laufende_warten(daten: Path, sekunden: float | None = None) -> str | None:
    """Windows-App: Ein anderer Start ist gerade dabei – warten, bis PauschPilot läuft. Liefert den Start-Link."""
    ende = time.monotonic() + (WARTEN if sekunden is None else sekunden)
    while time.monotonic() < ende:
        link = laeuft_schon(daten)
        if link:
            return link
        time.sleep(0.5)
    return None


def als_app_betreiben(ausgabe, server, link: str, adresse: str, daten: Path, version: str,
                      browser: bool = True) -> None:
    """Windows-App: Webserver im Hintergrund, im Vordergrund das eigene Fenster – bis es geschlossen wird.

    Daneben läuft das unsichtbare Steuerfenster (rk/infobereich.py): Über WM_CLOSE beendet das Setup PauschPilot, über
    ZEIGEN holt ein zweiter Start das Fenster nach vorn. Lässt sich das eigene Fenster nicht öffnen, zeigt das
    Steuerfenster ein Symbol an der Uhr und PauschPilot öffnet sich im Browser (bis „Beenden“ am Symbol).
    Beim Beenden darf eine laufende Anfrage (z. B. eine Abrechnung) noch höchstens 5 Sekunden fertig werden."""
    ib, fenster = ausgabe.ib, ausgabe.fenster
    beenden, angehalten = threading.Event(), threading.Event()
    im_fenster = [True]

    def webserver_anhalten():
        if not beenden.is_set():
            beenden.set()
            server.task_dispatcher.shutdown(timeout=5)
        angehalten.set()

    def von_aussen_beenden():  # Setup, Abmelden von Windows, „Beenden“ am Symbol
        if im_fenster[0]:
            fenster.schliessen()  # oeffnen() kehrt zurück, danach hält der Hauptfaden den Webserver an
            angehalten.wait(15)
        else:
            webserver_anhalten()

    def nach_vorne():  # zweiter Start: Fenster nach vorn, nach „Abmelden“ wieder anmelden
        ib.nach_vorne()
        fenster.anmelden_falls_noetig(link)

    aktionen = {ib.OEFFNEN: nach_vorne, ib.ORDNER: lambda: os.startfile(daten)}
    steuerung = ib.Infobereich(f"PauschPilot {version}", HIER.parent / SYMBOLDATEI, aktionen, von_aussen_beenden,
                               mit_symbol=False)
    steuerfaden = steuerung.im_hintergrund()

    def webserver():
        try:
            server.run()
        except Exception:
            traceback.print_exc()
        finally:
            if not beenden.is_set() and im_fenster[0]:  # Webserver ausgefallen: dann PauschPilot ganz beenden
                fenster.schliessen()
            elif not beenden.is_set():
                steuerung.schliessen()

    threading.Thread(target=webserver, name="Webserver", daemon=True).start()
    try:
        fenster.oeffnen(link, adresse, HIER.parent / SYMBOLDATEI, HIER.parent / FENSTERDATEN, ib.arbeitsflaeche())
    except fenster.KeinFenster as grund:
        print(f"Kein eigenes Fenster: {grund}", flush=True)
        im_fenster[0] = False
        ausgabe.hinweis(ausgabe.KEIN_FENSTER)
        aktionen[ib.OEFFNEN] = lambda: webbrowser.open(link)
        steuerung.symbol_einblenden()
        if browser:
            webbrowser.open(link)
        steuerfaden.join()
    webserver_anhalten()


def starten(args, ausgabe) -> int:
    daten = datenordner()
    try:
        daten.mkdir(parents=True, exist_ok=True)
    except OSError as fehler:
        ausgabe.fehler(f"Der Datenordner {daten} lässt sich nicht anlegen ({fehler}).")
        return 1

    link = laeuft_schon(daten)
    if link is None and not ausgabe.einzige_instanz(daten):
        link = auf_laufende_warten(daten)  # zweiter Klick, während PauschPilot noch startet
        if link is None:
            return 0
    if link:
        ausgabe.status("PauschPilot läuft schon – der Browser öffnet sich.")
        if not args.ohne_browser and not ausgabe.zeigen():
            webbrowser.open(link)
        return 0

    ausgabe.protokoll_beginnen(daten)
    vorbereiten(daten)
    from rk import VERSION, create_app, lokal
    app = create_app(str(daten))

    server, port = server_anlegen(app)
    if server is None:
        ausgabe.fehler(f"Die Ports {ERSTER_PORT} bis {ERSTER_PORT + VERSUCHE - 1} sind alle belegt. "
                       "Bitte andere Programme beenden oder den PC neu starten.")
        return 1
    schluessel = lokal.einrichten(app, port, windows_app=args.app)
    merker_schreiben(daten, port, schluessel)
    adresse = f"http://{HOST}:{port}"
    link = f"{adresse}/start/{schluessel}"
    if args.app:
        ausgabe.status(f"PauschPilot {VERSION} läuft – nur auf diesem PC.\n  Adresse:  {adresse}\n  Daten:    {daten}")
    else:
        ausgabe.status(f"""
  PauschPilot {VERSION} läuft – nur auf diesem PC.

  Adresse:  {adresse}
  Daten:    {daten}

  Dieses Fenster bitte offen lassen, solange du mit PauschPilot arbeitest.
  Zum Beenden einfach das Fenster schließen.
""")
    try:
        if args.app:
            als_app_betreiben(ausgabe, server, link, adresse, daten, VERSION, browser=not args.ohne_browser)
        else:
            if not args.ohne_browser:
                threading.Timer(0.5, webbrowser.open, args=(link,)).start()
            try:
                server.run()
            except KeyboardInterrupt:
                pass
    finally:
        merker_entfernen(daten, schluessel)
        if not args.app:
            server.close()
    if args.app:
        ausgabe.status("PauschPilot beendet.")
    return 0


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(description="PauschPilot auf diesem PC starten")
    parser.add_argument("--ohne-browser", action="store_true", help="Browser nicht von selbst öffnen")
    parser.add_argument("--app", action="store_true",
                        help="Als Windows-App im eigenen Fenster statt im Browser (so startet PauschPilot.exe)")
    args = parser.parse_args(argumente)
    if not args.app:
        return starten(args, Konsole())
    ausgabe = WindowsApp()
    try:
        return starten(args, ausgabe)
    except Exception as fehler:  # ohne Konsolenfenster sähe sonst niemand, warum PauschPilot nicht startet
        traceback.print_exc()
        text = f"PauschPilot ließ sich nicht starten:\n\n{fehler}"
        if ausgabe.protokoll:
            text += f"\n\nEinzelheiten stehen in {ausgabe.protokoll}"
        ausgabe.fehler(text)
        return 1


if __name__ == "__main__":
    sys.exit(main())
