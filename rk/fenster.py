"""Windows-App: PauschPilot in einem eigenen Fenster statt im Browser – Microsoft Edge WebView2 über pywebview.

Die Pakete dafür stehen in windows/requirements-app.txt und kommen nur ins Setup (nicht auf den Server).
Gestartet wird das Fenster von start_lokal.py --app (PauschPilot.exe).

* Fenster schließen beendet PauschPilot – auch wenn noch ein PDF-Fenster offen ist.
* Links mit target="_blank" zu PauschPilot selbst (PDFs, Belegfotos, Vorschau) öffnen ein weiteres Fenster. Adressen
  außerhalb (pauschpilot.de, mailto:) öffnen den Standardbrowser bzw. das Mailprogramm – auch ohne target="_blank".
  Downloads (DATEV, Sicherung) fragen nach dem Speicherort.
* Rechtsklick-Menü (Kopieren, Einfügen, Drucken, Zurück) und Tastenkürzel (Strg+P, Strg+F, F5, Alt+←) sind an, die
  Entwicklerwerkzeuge bleiben aus.
* Angemeldet wird „admin“ über den Start-Link, ohne Passwort. Ein zweiter Start bei offenem Fenster holt es nach vorn
  und meldet wieder an, falls es gerade die Anmeldeseite zeigt (anmelden_falls_noetig). Cookies und Zwischenspeicher
  des Fensters liegen im Programmordner unter „Fenster“ (nicht bei den Daten, nicht in der Sicherung; die
  Deinstallation entfernt sie).
* Fehlt die WebView2 Runtime oder startet sie nicht, meldet oeffnen() das mit KeinFenster. start_lokal.py öffnet
  PauschPilot dann im Browser, mit Symbol an der Uhr.

_anpassen ändert zwei Methoden von pywebview (EdgeChrome in webview/platforms/edgechromium.py), geprüft mit
pywebview 6.2.1. Bei einem Update von pywebview on_webview_ready und on_new_window_request dort vergleichen.
"""
import threading
import traceback
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

TITEL = "PauschPilot"
GROESSE = (1280, 860)  # Hauptfenster höchstens so groß; auf kleinen Bildschirmen kleiner (groesse)
MINDESTENS = (820, 560)
NEBENFENSTER = (1000, 860)  # PDFs und Belegfotos
LOKALISIERUNG = {
    "global.quitConfirmation": "Möchtest du PauschPilot wirklich beenden?",
    "global.ok": "OK",
    "global.quit": "Beenden",
    "global.cancel": "Abbrechen",
    "global.saveFile": "Datei speichern",
    "windows.fileFilter.allFiles": "Alle Dateien",
    "windows.fileFilter.otherFiles": "Andere Dateitypen",
}


class KeinFenster(RuntimeError):
    """Das eigene Fenster ließ sich nicht öffnen (meist fehlt die Microsoft Edge WebView2 Runtime)."""


def ist_eigene_adresse(uri: str, adresse: str) -> bool:
    """Gehört die Adresse zu diesem PauschPilot (http://127.0.0.1:<port> bzw. localhost:<port>)?"""
    try:
        teile, eigen = urlsplit(uri), urlsplit(adresse)
        return (teile.scheme == "http" and (teile.hostname or "") in ("127.0.0.1", "localhost")
                and teile.port == eigen.port)
    except ValueError:
        return False


def neues_fenster_ziel(uri: str, adresse: str) -> str:
    """Wohin ein Link mit target="_blank" führt: "fenster" (PauschPilot selbst), "extern" (Browser, Mailprogramm)
    oder "" (nichts tun, z. B. javascript:)."""
    if ist_eigene_adresse(uri, adresse):
        return "fenster"
    if urlsplit(uri).scheme in ("http", "https", "mailto"):
        return "extern"
    return ""


def nach_aussen(uri: str, adresse: str) -> bool:
    """Soll ein Klick im Fenster stattdessen außerhalb aufgehen (andere Websites, mailto:)?"""
    return urlsplit(uri).scheme in ("http", "https", "mailto") and not ist_eigene_adresse(uri, adresse)


def groesse(flaeche: tuple[int, int] | None) -> tuple[int, int]:
    """Größe des Hauptfensters: GROESSE, höchstens 92 % der freien Bildschirmfläche, mindestens MINDESTENS."""
    if not flaeche:
        return GROESSE
    breite = max(MINDESTENS[0], min(GROESSE[0], int(flaeche[0] * 0.92)))
    hoehe = max(MINDESTENS[1], min(GROESSE[1], int(flaeche[1] * 0.92)))
    return breite, hoehe


def _anpassen(EdgeChrome, adresse: str, nebenfenster, fehlgeschlagen) -> None:
    """pywebview für PauschPilot einstellen (siehe oben): Tastenkürzel und Rechtsklick an, externe Adressen nach
    außen, eigene Links mit target="_blank" in ein weiteres Fenster, Startfehler melden statt leerem Fenster."""
    bereit_original = EdgeChrome.on_webview_ready

    def on_webview_ready(self, sender, args):
        if not args.IsSuccess:
            fehlgeschlagen(str(args.InitializationException))
        bereit_original(self, sender, args)
        if not args.IsSuccess:
            return
        kern = sender.CoreWebView2
        kern.Settings.AreBrowserAcceleratorKeysEnabled = True
        kern.Settings.AreDefaultContextMenusEnabled = True

        def navigation(_sender, ereignis):
            uri = str(ereignis.Uri)
            if nach_aussen(uri, adresse):
                ereignis.Cancel = True
                webbrowser.open(uri)

        kern.NavigationStarting += navigation

    def on_new_window_request(self, sender, args):
        args.set_Handled(True)
        uri = str(args.get_Uri())
        ziel = neues_fenster_ziel(uri, adresse)
        if ziel == "fenster":
            nebenfenster(uri)
        elif ziel == "extern":
            webbrowser.open(uri)

    EdgeChrome.on_webview_ready = on_webview_ready
    EdgeChrome.on_new_window_request = on_new_window_request


def schliessen() -> None:
    """Alle PauschPilot-Fenster schließen; oeffnen() kehrt dann zurück. Geht aus jedem Faden."""
    try:
        import webview
    except Exception:
        return
    for fenster in list(webview.windows):
        try:
            fenster.destroy()
        except Exception:
            traceback.print_exc()


def anmelden_falls_noetig(link: str) -> None:
    """Zeigt das Hauptfenster die Anmeldeseite (z. B. nach „Abmelden“), meldet der Start-Link „admin“ wieder an –
    so wirkt „PauschPilot im Startmenü öffnen“ bei offenem Fenster wie ein frischer Start. Geht aus jedem Faden."""
    try:
        import webview
        if webview.windows and "/anmelden" in (webview.windows[0].get_current_url() or ""):
            webview.windows[0].load_url(link)
    except Exception:
        traceback.print_exc()


def oeffnen(link: str, adresse: str, symbol_datei: Path | None, speicher: Path,
            flaeche: tuple[int, int] | None = None) -> None:
    """Öffnet PauschPilot im eigenen Fenster und kehrt erst zurück, wenn es geschlossen ist (im Hauptfaden aufrufen).
    link: Start-Link; adresse: http://127.0.0.1:<port>; speicher: Ordner für Anmeldung und Zwischenspeicher."""
    try:
        import webview
        from webview.platforms import winforms  # entscheidet beim Laden, womit pywebview darstellt
    except Exception as fehler:
        raise KeinFenster(f"Die Bausteine für das Fenster lassen sich nicht laden: {fehler!r}") from fehler
    if getattr(winforms, "renderer", "") != "edgechromium":
        raise KeinFenster("Microsoft Edge WebView2 Runtime (oder .NET Framework 4.6.2) nicht gefunden.")
    from webview.platforms import edgechromium

    fehler = []

    def nebenfenster(uri):
        breite, hoehe = NEBENFENSTER
        threading.Thread(target=webview.create_window, args=(TITEL, uri), daemon=True,
                         kwargs={"width": breite, "height": hoehe, "min_size": MINDESTENS, "text_select": True,
                                 "zoomable": True}).start()

    def fehlgeschlagen(text):
        fehler.append(text)
        threading.Thread(target=schliessen, daemon=True).start()

    _anpassen(edgechromium.EdgeChrome, adresse, nebenfenster, fehlgeschlagen)
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    breite, hoehe = groesse(flaeche)
    haupt = webview.create_window(TITEL, link, width=breite, height=hoehe, min_size=MINDESTENS, text_select=True,
                                  zoomable=True)
    haupt.events.closed += lambda: schliessen()  # Hauptfenster zu: auch PDF-Fenster schließen
    speicher.mkdir(parents=True, exist_ok=True)
    symbol = str(symbol_datei) if symbol_datei and Path(symbol_datei).is_file() else None
    webview.start(private_mode=False, storage_path=str(speicher), icon=symbol, localization=LOKALISIERUNG)
    if fehler:
        raise KeinFenster(f"Das Fenster ließ sich nicht starten: {fehler[0]}")
