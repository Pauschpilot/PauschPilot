"""Windows-App (Setup, PauschPilot.exe → start_lokal.py --app): eigenes Fenster, Steuerfenster und – ohne WebView2 –
Symbol an der Uhr, Meldungen als Fenster, Protokolldatei, eigene Hinweise in den Seiten.

Fenster und Symbol brauchen Windows. Hier läuft rk/infobereich.py gegen nachgebaute Windows-Funktionen
(FalschesWindows), rk/fenster.py gegen nachgebaute pywebview-Teile, und start_lokal.py bekommt nachgebaute Module
(FalscherInfobereich, FalschesFenster). Unter Windows zu prüfen: Fenster, PDFs, Downloads, zweiter Start,
Setup-Aktualisierung bei laufendem PauschPilot, Rückfall auf Browser und Symbol ohne WebView2."""
import ctypes
import sys
import threading
import types
from pathlib import Path

import pytest

import start_lokal
from rk import fenster as fe
from rk import infobereich as ib
from rk import lokal
from test_app import anmelden, db
from test_lokal import PORT, einrichten, laufende_sitzung, pc  # noqa: F401 (laufende_sitzung ist eine Vorlage)


# ---------------------------------------------------------------- Hinweise in den Seiten

@pytest.fixture()
def app_modus(app):
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    return app, lokal.einrichten(app, PORT, windows_app=True)


def test_hinweise_der_windows_app(app_modus):
    app, schluessel = app_modus
    assert app.config["LOKAL_APP"] is True
    c = pc(app)
    seite = c.get("/anmelden").get_data(as_text=True)
    assert "PauschPilot im Startmenü öffnen" in seite and "Programmordner" not in seite
    einrichten(c, schluessel)
    hilfe = c.get("/hilfe").get_data(as_text=True)
    for text in ("eigenen\n          Fenster", "das neue Setup ausführen", "Deinstallieren", "pauschpilot.log", "WebView2",
                 app.config["DATEN"]):
        assert text in hilfe, text
    assert "ZIP entpacken" not in hilfe and "start_lokal.py" not in hilfe and "Konsolenfenster" not in hilfe
    profil = c.get("/profil").get_data(as_text=True)
    assert "über das Startmenü" in profil and "Passwort ändern" not in profil and "Zwei-Faktor" not in profil
    ueber = c.get("/ueber").get_data(as_text=True)
    for text in ("NSIS", "pywebview", "pythonnet", "Microsoft.Web.WebView2", "proxy_tools"):
        assert text in ueber, text


def test_hinweise_beim_start_aus_dem_quellcode(app):
    """Ohne Setup (python start_lokal.py): Hinweise für Konsole und Browser, nichts mehr vom früheren Windows-ZIP."""
    app.config["SERVER_NAME"] = f"127.0.0.1:{PORT}"
    schluessel = lokal.einrichten(app, PORT)
    assert app.config["LOKAL_APP"] is False
    c = pc(app)
    anmeldung = c.get("/anmelden").get_data(as_text=True)
    assert "PauschPilot mit start_lokal.py neu starten" in anmeldung and "PauschPilot starten“" not in anmeldung
    einrichten(c, schluessel)
    hilfe = c.get("/hilfe").get_data(as_text=True)
    assert "<code>python start_lokal.py</code> ausführen" in hilfe and "Strg+C" in hilfe
    for text in ("ZIP entpacken", "„PauschPilot starten“", "WebView2", "Startmenü"):
        assert text not in hilfe, text
    profil = c.get("/profil").get_data(as_text=True)
    assert "mit start_lokal.py" in profil and "Anmeldung an Windows" not in profil
    ueber = c.get("/ueber").get_data(as_text=True)
    for text in ("NSIS", "pywebview", "python-build-standalone", "Container-Abbilder"):
        assert text not in ueber, text


def test_lizenzen_der_app_pakete():
    """Jedes Paket aus windows/requirements-app.txt steht in KOMPONENTEN_APP und hat einen Lizenztext dabei."""
    from rk import lizenzen
    datei = Path(start_lokal.HIER) / "windows" / "requirements-app.txt"
    pakete = {z.split("#")[0].split("==")[0].strip().lower() for z in datei.read_text(encoding="utf-8").splitlines()
              if z.split("#")[0].strip()}
    eintraege = {k["paket"].lower(): k for k in lizenzen.KOMPONENTEN_APP}
    assert pakete <= set(eintraege)
    for k in lizenzen.KOMPONENTEN_APP:
        for _, kopie, _ in k["dateien"]:
            assert (lizenzen.ORDNER / kopie).read_text(encoding="utf-8").strip(), kopie
    assert all(t["text"] for k in lizenzen.komponenten(app=True) for t in k["texte"])
    assert len(lizenzen.komponenten(app=True)) == len(lizenzen.KOMPONENTEN) + len(lizenzen.KOMPONENTEN_APP)


# ---------------------------------------------------------------- Symbol an der Uhr (rk/infobereich.py)

class FalschesWindows:
    """Nachgebaute Windows-Funktionen: merken sich die Aufrufe."""
    TASKLEISTE = 0xC123

    def __init__(self, menue_wahl=0):
        s = ib.strukturen()
        self.NOTIFYICONDATAW, self.MSG, self.POINT = s.NOTIFYICONDATAW, s.MSG, s.POINT
        self.WNDCLASSW = types.SimpleNamespace
        self.WNDPROC = lambda funktion: funktion
        self.menue_wahl = menue_wahl
        self.symbole = []  # (Aktion, Tipp)
        self.menue = []
        self.standard = None
        self.zerstoert = []
        self.nachrichten = []

    def RegisterClassW(self, klasse):
        self.klasse = klasse
        return 1

    def CreateWindowExW(self, stil, klasse, titel, *rest):
        self.fensterklasse = klasse
        return 4711

    def GetModuleHandleW(self, name):
        return 1

    def RegisterWindowMessageW(self, name):
        return self.TASKLEISTE if name == "TaskbarCreated" else 0

    def GetSystemMetrics(self, art):
        return 24

    def LoadImageW(self, *argumente):
        return 0  # Datei fehlt: Standardsymbol

    def LoadIconW(self, modul, name):
        return 99

    def DestroyIcon(self, griff):
        pass

    def Shell_NotifyIconW(self, aktion, daten):
        d = daten._obj
        self.symbole.append((aktion, d.szTip, d.hIcon, d.uCallbackMessage))
        return 1

    def CreatePopupMenu(self):
        self.menue = []
        return 7

    def AppendMenuW(self, menue, art, befehl, text):
        self.menue.append((art, befehl, text))
        return 1

    def SetMenuDefaultItem(self, menue, befehl, nach_position):
        self.standard = befehl
        return 1

    def GetCursorPos(self, punkt):
        return 1

    def TrackPopupMenu(self, *argumente):
        return self.menue_wahl

    def PostMessageW(self, hwnd, nachricht, wparam, lparam):
        self.nachrichten.append(nachricht)
        return 1

    def DestroyMenu(self, menue):
        return 1

    def DestroyWindow(self, hwnd):
        self.zerstoert.append(hwnd)
        return 1

    def PostQuitMessage(self, code):
        self.ende = True

    def GetMessageW(self, *argumente):
        return 0  # Schleife endet sofort

    def DefWindowProcW(self, *argumente):
        return 12345

    # Steuerfenster: zweiter Start, Fenster nach vorn, Bildschirmgröße
    RECT = ib.w.RECT
    WNDENUMPROC = staticmethod(lambda funktion: funktion)
    andere = 0  # Steuerfenster eines anderen PauschPilot (0 = keins)
    fenster_liste = ()  # (hwnd, prozess, sichtbar, minimiert)
    gezeigt = ()

    def FindWindowW(self, klasse, titel):
        self.gesucht = klasse
        return self.andere

    def AllowSetForegroundWindow(self, prozess):
        self.erlaubt = prozess
        return 1

    def GetCurrentProcessId(self):
        return 42

    def EnumWindows(self, rueckruf, wert):
        for hwnd, *_ in self.fenster_liste:
            if not rueckruf(hwnd, wert):
                break
        return 1

    def GetWindowThreadProcessId(self, hwnd, prozess):
        prozess._obj.value = next(p for h, p, *_ in self.fenster_liste if h == hwnd)
        return 1

    def IsWindowVisible(self, hwnd):
        return next(s for h, _, s, _ in self.fenster_liste if h == hwnd)

    def IsIconic(self, hwnd):
        return next(m for h, _, _, m in self.fenster_liste if h == hwnd)

    def ShowWindow(self, hwnd, art):
        self.gezeigt += (("zeigen", hwnd, art),)
        return 1

    def SetForegroundWindow(self, hwnd):
        self.gezeigt += (("vorne", hwnd),)
        return 1

    def SystemParametersInfoW(self, art, wert, flaeche, merker):
        r = flaeche._obj
        r.left, r.top, r.right, r.bottom = 0, 0, 2880, 1680
        return 1

    def GetDpiForSystem(self):
        return 144  # 150 %


@pytest.fixture()
def windows(monkeypatch):
    falsch = FalschesWindows()
    monkeypatch.setattr(ib, "_api", falsch)
    return falsch


def symbol_anlegen(aktionen=None):
    ende = []
    s = ib.Infobereich("PauschPilot 9.9.9", Path("fehlt.ico"), aktionen or {}, beim_ende=lambda: ende.append(1))
    s.anlegen()
    return s, ende


def test_symbol_wird_angelegt(windows):
    s, _ = symbol_anlegen()
    assert windows.fensterklasse == ib.FENSTERKLASSE == "PauschPilotApp"
    assert windows.symbole == [(ib.NIM_ADD, "PauschPilot 9.9.9", 99, ib.RUECKRUF)]  # Standardsymbol, da Datei fehlt


def test_linksklick_oeffnet_einmal_auch_beim_doppelklick(windows):
    geoeffnet = []
    s, _ = symbol_anlegen({ib.OEFFNEN: lambda: geoeffnet.append(1)})
    for _ in range(2):
        assert s._fensterfunktion(s.hwnd, ib.RUECKRUF, 1, ib.WM_LBUTTONUP) == 0
    assert geoeffnet == [1]


def test_rechtsklick_zeigt_menue(windows):
    ordner = []
    windows.menue_wahl = ib.ORDNER
    s, ende = symbol_anlegen({ib.ORDNER: lambda: ordner.append(1)})
    s._fensterfunktion(s.hwnd, ib.RUECKRUF, 1, ib.WM_RBUTTONUP)
    assert [text for _, _, text in windows.menue] == ["PauschPilot öffnen", "Datenordner öffnen", None, "Beenden"]
    assert windows.standard == ib.OEFFNEN and ordner == [1] and not ende
    assert ib.WM_NULL in windows.nachrichten


def test_beenden_im_menue(windows):
    windows.menue_wahl = ib.BEENDEN
    s, ende = symbol_anlegen()
    s._fensterfunktion(s.hwnd, ib.RUECKRUF, 1, ib.WM_RBUTTONUP)
    assert ende == [1] and windows.zerstoert == [s.hwnd]
    assert windows.symbole[-1][0] == ib.NIM_DELETE


def test_setup_beendet_mit_wm_close_und_ende_laeuft_nur_einmal(windows):
    s, ende = symbol_anlegen()
    s._fensterfunktion(s.hwnd, ib.WM_CLOSE, 0, 0)
    s._fensterfunktion(s.hwnd, ib.WM_ENDSESSION, 1, 0)
    s.ausfuehren()
    assert ende == [1]
    s._fensterfunktion(s.hwnd, ib.WM_DESTROY, 0, 0)
    assert windows.ende


def test_abmelden_von_windows(windows):
    s, ende = symbol_anlegen()
    assert s._fensterfunktion(s.hwnd, ib.WM_QUERYENDSESSION, 0, 0) == 1
    s._fensterfunktion(s.hwnd, ib.WM_ENDSESSION, 0, 0)  # Abmelden abgebrochen
    assert not ende
    s._fensterfunktion(s.hwnd, ib.WM_ENDSESSION, 1, 0)
    assert ende == [1]


def test_symbol_kommt_nach_neustart_der_taskleiste_wieder(windows):
    s, _ = symbol_anlegen()
    s._fensterfunktion(s.hwnd, FalschesWindows.TASKLEISTE, 0, 0)
    assert [a for a, *_ in windows.symbole] == [ib.NIM_ADD, ib.NIM_ADD]


def test_fehler_in_einer_aktion_bleibt_im_protokoll(windows, capsys):
    s, _ = symbol_anlegen({ib.OEFFNEN: lambda: 1 / 0})
    assert s._fensterfunktion(s.hwnd, ib.RUECKRUF, 1, ib.WM_LBUTTONUP) == 0
    assert "ZeroDivisionError" in capsys.readouterr().err
    assert s._fensterfunktion(s.hwnd, 0x9999, 0, 0) == 12345  # Unbekanntes an Windows weiterreichen


def test_tipp_hoechstens_127_zeichen():
    assert len(ib.Infobereich("x" * 200, None, {}, lambda: None).tipp) == 127


@pytest.mark.skipif(sys.platform == "win32", reason="nur ohne Windows")
def test_ohne_windows_klare_meldung():
    with pytest.raises(OSError, match="nur unter Windows"):
        ib._windows()


def test_steuerfenster_ohne_symbol(windows):
    """Neben dem eigenen Fenster: kein Symbol – bis es nachträglich eingeblendet wird (kein WebView2)."""
    ende = []
    s = ib.Infobereich("PauschPilot 9.9.9", None, {}, beim_ende=lambda: ende.append(1), mit_symbol=False)
    s.anlegen()
    assert windows.symbole == []
    s._fensterfunktion(s.hwnd, FalschesWindows.TASKLEISTE, 0, 0)
    assert windows.symbole == []
    s.symbol_einblenden()
    assert ib.EINBLENDEN in windows.nachrichten
    s._fensterfunktion(s.hwnd, ib.EINBLENDEN, 0, 0)
    assert [a for a, *_ in windows.symbole] == [ib.NIM_ADD]


def test_steuerfenster_beendet_ohne_symbol(windows):
    ende = []
    s = ib.Infobereich("PauschPilot", None, {}, beim_ende=lambda: ende.append(1), mit_symbol=False)
    s.anlegen()
    s._fensterfunktion(s.hwnd, ib.WM_CLOSE, 0, 0)
    assert ende == [1] and windows.zerstoert == [s.hwnd] and windows.symbole == []


def test_zweiter_start_meldet_sich_beim_ersten(windows):
    gezeigt = []
    s, _ = symbol_anlegen({ib.OEFFNEN: lambda: gezeigt.append(1)})
    for _ in range(2):  # ZEIGEN wirkt jedes Mal, auch kurz hintereinander
        s._fensterfunktion(s.hwnd, ib.ZEIGEN, 0, 0)
    assert gezeigt == [1, 1]
    assert ib.zeigen_lassen() is False and windows.gesucht == "PauschPilotApp"
    windows.andere = 815
    assert ib.zeigen_lassen() is True
    assert windows.erlaubt == ib.ASFW_ANY and windows.nachrichten[-1] == ib.ZEIGEN


def test_eigenes_fenster_nach_vorne(windows):
    windows.fenster_liste = ((1, 7, True, False), (2, 42, False, False), (3, 42, True, True), (4, 42, True, False))
    assert ib.nach_vorne() is True
    assert windows.gezeigt == (("zeigen", 3, ib.SW_RESTORE), ("vorne", 3))  # erstes sichtbares eigenes, minimiert
    windows.fenster_liste = ((1, 7, True, False),)
    windows.gezeigt = ()
    assert ib.nach_vorne() is False and windows.gezeigt == ()


def test_arbeitsflaeche_wie_bei_100_prozent(windows):
    assert ib.arbeitsflaeche() == (1920, 1120)


@pytest.mark.skipif(sys.platform != "win32", reason="Größen der Windows-Typen gibt es nur unter Windows")
def test_symbolstruktur_wie_unter_windows():
    """NOTIFYICONDATAW hat unter 64-Bit-Windows 976 Bytes (sonst lehnt Windows das Symbol ab)."""
    assert ctypes.sizeof(ib.strukturen().NOTIFYICONDATAW) == 976


# ---------------------------------------------------------------- Eigenes Fenster (rk/fenster.py)

ADRESSE = "http://127.0.0.1:8095"


@pytest.mark.parametrize("uri, ziel", [
    ("http://127.0.0.1:8095/abrechnung/3/pdf", "fenster"),
    ("http://localhost:8095/bewirtung/1/vorschau", "fenster"),
    ("http://127.0.0.1:8096/", "extern"),  # anderes PauschPilot
    ("https://pauschpilot.de/impressum/", "extern"),
    ("mailto:mayday@pauschpilot.de?subject=x", "extern"),
    ("javascript:alert(1)", ""),
    ("file:///C:/Windows/win.ini", ""),
])
def test_links_mit_neuem_fenster(uri, ziel):
    assert fe.neues_fenster_ziel(uri, ADRESSE) == ziel


@pytest.mark.parametrize("uri, aussen", [
    ("http://127.0.0.1:8095/reisen", False),
    ("about:blank", False),
    ("data:text/html,hallo", False),
    ("https://www.bundesfinanzministerium.de/", True),
    ("mailto:mayday@pauschpilot.de", True),
])
def test_klicks_nach_aussen(uri, aussen):
    assert fe.nach_aussen(uri, ADRESSE) is aussen


def test_fenstergroesse():
    assert fe.groesse(None) == fe.GROESSE
    assert fe.groesse((2560, 1400)) == (1280, 860)
    assert fe.groesse((1366, 728)) == (1256, 669)  # kleiner Laptop: 92 % der freien Fläche
    assert fe.groesse((800, 500)) == fe.MINDESTENS


class Ereignis:
    def __init__(self):
        self.funktionen = []

    def __iadd__(self, funktion):
        self.funktionen.append(funktion)
        return self


def edge_nachbau():
    """EdgeChrome aus pywebview, so weit _anpassen es braucht."""
    class EdgeChrome:
        bereit = []

        def on_webview_ready(self, sender, args):
            EdgeChrome.bereit.append(args.IsSuccess)

        def on_new_window_request(self, sender, args):
            raise AssertionError("ersetzt")

    kern = types.SimpleNamespace(Settings=types.SimpleNamespace(AreBrowserAcceleratorKeysEnabled=False,
                                                                AreDefaultContextMenusEnabled=False),
                                 NavigationStarting=Ereignis())
    return EdgeChrome, types.SimpleNamespace(CoreWebView2=kern)


class NeuesFenster:
    def __init__(self, uri):
        self.uri = uri
        self.handled = False

    def set_Handled(self, wert):
        self.handled = wert

    def get_Uri(self):
        return self.uri


def test_pywebview_anpassen(monkeypatch):
    geoeffnet, neben, fehler = [], [], []
    monkeypatch.setattr(fe.webbrowser, "open", geoeffnet.append)
    EdgeChrome, sender = edge_nachbau()
    fe._anpassen(EdgeChrome, ADRESSE, neben.append, fehler.append)
    edge = EdgeChrome()
    edge.on_webview_ready(sender, types.SimpleNamespace(IsSuccess=True))
    kern = sender.CoreWebView2
    assert EdgeChrome.bereit == [True] and fehler == []
    assert kern.Settings.AreBrowserAcceleratorKeysEnabled and kern.Settings.AreDefaultContextMenusEnabled
    # Klick auf eine andere Website: nicht im Fenster, sondern im Browser
    navigation = kern.NavigationStarting.funktionen[0]
    aussen = types.SimpleNamespace(Uri="https://pauschpilot.de/", Cancel=False)
    innen = types.SimpleNamespace(Uri=ADRESSE + "/reisen", Cancel=False)
    navigation(None, aussen)
    navigation(None, innen)
    assert aussen.Cancel and not innen.Cancel and geoeffnet == ["https://pauschpilot.de/"]
    # target="_blank": eigenes PDF in ein weiteres Fenster, Spenden-Link in den Browser, javascript: gar nicht
    for uri in (ADRESSE + "/abrechnung/1/pdf", "https://buymeacoffee.com/pauschpilot.de", "javascript:void(0)"):
        anfrage = NeuesFenster(uri)
        edge.on_new_window_request(None, anfrage)
        assert anfrage.handled
    assert neben == [ADRESSE + "/abrechnung/1/pdf"]
    assert geoeffnet[-1] == "https://buymeacoffee.com/pauschpilot.de" and len(geoeffnet) == 2


def test_pywebview_startfehler_statt_leerem_fenster():
    fehler = []
    EdgeChrome, sender = edge_nachbau()
    fe._anpassen(EdgeChrome, ADRESSE, lambda uri: None, fehler.append)
    EdgeChrome().on_webview_ready(sender, types.SimpleNamespace(IsSuccess=False, InitializationException="kaputt"))
    assert fehler == ["kaputt"] and EdgeChrome.bereit == [False]
    assert not sender.CoreWebView2.Settings.AreBrowserAcceleratorKeysEnabled


def test_ohne_pywebview_kein_fenster(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "webview", None)  # „import webview“ schlägt fehl
    with pytest.raises(fe.KeinFenster):
        fe.oeffnen(ADRESSE + "/start/x", ADRESSE, None, tmp_path / "Fenster")
    fe.schliessen()  # ohne pywebview: nichts zu tun, kein Fehler


# ---------------------------------------------------------------- Start als Windows-App (start_lokal.py --app)

class FalscherInfobereich:
    """Ersatz für rk.infobereich: merkt sich Meldungen und das Steuerfenster."""
    OEFFNEN, ORDNER = ib.OEFFNEN, ib.ORDNER

    def __init__(self, antwort=True, einzig=True):
        self.antwort = antwort
        self.einzig = einzig
        self.anderes_laeuft = False
        self.meldungen = []
        self.fragen = []
        self.steuerung = None

    def scharf_darstellen(self):
        pass

    def meldung(self, text, fehler=False):
        self.meldungen.append((text, fehler))

    def frage(self, text):
        self.fragen.append(text)
        return self.antwort

    def einzige_instanz(self, name):
        self.name = name
        return self.einzig

    def zeigen_lassen(self):
        return self.anderes_laeuft

    def nach_vorne(self):
        return True

    def arbeitsflaeche(self):
        return (1920, 1040)

    def Infobereich(self, tipp, symbol_datei, aktionen, beim_ende, mit_symbol=True):
        falsch = self

        class Steuerung:
            def __init__(self):
                self.tipp, self.symbol_datei, self.aktionen = tipp, symbol_datei, aktionen
                self.beim_ende, self.mit_symbol = beim_ende, mit_symbol
                falsch.steuerung = self

            def im_hintergrund(self):
                steuerung = self

                class Faden:
                    def join(self):  # wie „Beenden“ am Symbol
                        steuerung.beim_ende()
                return Faden()

            def symbol_einblenden(self):
                self.mit_symbol = True

            def schliessen(self):
                pass
        return Steuerung()


class FalschesFenster:
    """Ersatz für rk.fenster: das Fenster ist offen, bis schliessen() kommt (oder gleich zu, wenn offen_bis_zu)."""
    KeinFenster = fe.KeinFenster

    def __init__(self, offen_bis_zu=False, fehler=None):
        self.offen_bis_zu = offen_bis_zu
        self.fehler = fehler
        self.zu = threading.Event()
        self.geoeffnet = []
        self.angemeldet = []

    def anmelden_falls_noetig(self, link):
        self.angemeldet.append(link)

    def oeffnen(self, link, adresse, symbol_datei, speicher, flaeche=None):
        self.geoeffnet.append((link, adresse, symbol_datei, speicher, flaeche))
        if self.fehler:
            raise self.fehler
        if self.offen_bis_zu:
            assert self.zu.wait(5)

    def schliessen(self):
        self.zu.set()


class FalscherServer:
    def __init__(self):
        self.halt = threading.Event()
        self.task_dispatcher = types.SimpleNamespace(shutdown=lambda timeout: self.halt.set())

    def run(self):
        self.halt.wait(5)

    def close(self):
        pass


@pytest.fixture()
def app_start(tmp_path, monkeypatch):
    """start_lokal.main mit --app, aber ohne Windows, ohne echten Webserver und ohne Browser."""
    for name in ("stdout", "stderr"):
        monkeypatch.setattr(sys, name, getattr(sys, name))  # protokoll_beginnen lenkt sie um – danach zurück
    monkeypatch.setenv("RK_DATEN", str(tmp_path))
    geoeffnet = []
    monkeypatch.setattr(start_lokal.webbrowser, "open", geoeffnet.append)
    falsch, fenster = FalscherInfobereich(), FalschesFenster()
    echte = start_lokal.WindowsApp
    monkeypatch.setattr(start_lokal, "WindowsApp", lambda: echte(falsch, s.fenster))
    server = FalscherServer()
    monkeypatch.setattr(start_lokal, "server_anlegen", lambda app: (server, 8095))
    s = types.SimpleNamespace(daten=tmp_path, ib=falsch, fenster=fenster, geoeffnet=geoeffnet, server=server)
    return s


def test_start_im_eigenen_fenster(app_start):
    s = app_start
    assert start_lokal.main(["--app"]) == 0
    assert s.ib.meldungen == [] and s.ib.name.startswith("Local\\PauschPilot-")
    link, adresse, symbol, speicher, flaeche = s.fenster.geoeffnet[0]
    assert link.startswith("http://127.0.0.1:8095/start/") and adresse == "http://127.0.0.1:8095"
    assert symbol == start_lokal.HIER.parent / "PauschPilot.ico" and speicher == start_lokal.HIER.parent / "Fenster"
    assert flaeche == (1920, 1040)
    assert s.geoeffnet == []  # kein Browser
    assert s.ib.steuerung.mit_symbol is False  # kein Symbol an der Uhr
    assert s.server.halt.is_set()  # Fenster zu: Webserver angehalten
    assert not (s.daten / start_lokal.MERKER).exists()
    protokoll = (s.daten / start_lokal.PROTOKOLL).read_text(encoding="utf-8")
    assert "PauschPilot gestartet am" in protokoll and "läuft – nur auf diesem PC" in protokoll
    assert "PauschPilot beendet." in protokoll


def test_setup_beendet_das_offene_fenster(app_start):
    """WM_CLOSE vom Setup: Fenster zu, Webserver angehalten – erst dann geht es im Setup weiter."""
    s = app_start
    s.fenster.offen_bis_zu = True
    faden = threading.Thread(target=start_lokal.main, args=(["--app"],))
    faden.start()
    for _ in range(100):
        if s.ib.steuerung and s.fenster.geoeffnet:
            break
        threading.Event().wait(0.05)
    assert not s.server.halt.is_set()
    s.ib.steuerung.beim_ende()  # so wie das Steuerfenster bei WM_CLOSE
    assert s.fenster.zu.is_set() and s.server.halt.is_set()
    faden.join(5)
    assert not faden.is_alive()


def test_ohne_webview2_im_browser_mit_symbol(app_start):
    s = app_start
    s.fenster.fehler = fe.KeinFenster("WebView2 fehlt")
    assert start_lokal.main(["--app"]) == 0
    text, fehler = s.ib.meldungen[0]
    assert "WebView2" in text and "Symbol" in text and not fehler
    assert s.ib.steuerung.mit_symbol is True
    assert len(s.geoeffnet) == 1 and s.geoeffnet[0].startswith("http://127.0.0.1:8095/start/")
    s.ib.steuerung.aktionen[ib.OEFFNEN]()  # Klick aufs Symbol öffnet jetzt den Browser
    assert len(s.geoeffnet) == 2
    assert s.server.halt.is_set()  # „Beenden“ am Symbol
    assert "WebView2 fehlt" in (s.daten / start_lokal.PROTOKOLL).read_text(encoding="utf-8")


def test_zweiter_start_holt_das_fenster_nach_vorn(app_start, laufende_sitzung):
    start_lokal.merker_schreiben(app_start.daten, laufende_sitzung, "abc")
    app_start.ib.anderes_laeuft = True
    assert start_lokal.main(["--app"]) == 0
    assert app_start.geoeffnet == [] and app_start.ib.meldungen == [] and app_start.fenster.geoeffnet == []


def test_windows_app_laeuft_schon(app_start, laufende_sitzung):
    """Läuft PauschPilot ohne Steuerfenster (Start aus dem Quellcode), öffnet ein Start der App den Browser dazu."""
    start_lokal.merker_schreiben(app_start.daten, laufende_sitzung, "abc")
    assert start_lokal.main(["--app"]) == 0
    assert app_start.geoeffnet == [f"http://127.0.0.1:{laufende_sitzung}/start/abc"]
    assert app_start.ib.meldungen == []  # kein zusätzliches Fenster, nur der Browser
    assert not (app_start.daten / start_lokal.PROTOKOLL).exists()  # Protokoll der laufenden Sitzung bleibt


def test_zweiter_start_waehrend_der_erste_noch_startet(app_start, monkeypatch, laufende_sitzung):
    app_start.ib.einzig = False
    monkeypatch.setattr(start_lokal, "WARTEN", 0.3)
    assert start_lokal.main(["--app"]) == 0  # der erste kommt nicht hoch: still beenden
    assert app_start.geoeffnet == []
    faden = threading.Timer(0.2, start_lokal.merker_schreiben, args=(app_start.daten, laufende_sitzung, "abc"))
    faden.start()
    monkeypatch.setattr(start_lokal, "WARTEN", 5)
    assert start_lokal.main(["--app"]) == 0
    assert app_start.geoeffnet == [f"http://127.0.0.1:{laufende_sitzung}/start/abc"]


def test_zweiter_start_meldet_im_fenster_wieder_an(app_start):
    """„PauschPilot im Startmenü öffnen“ bei offenem Fenster: nach vorn holen und nach „Abmelden“ wieder anmelden."""
    s = app_start
    assert start_lokal.main(["--app"]) == 0
    s.ib.steuerung.aktionen[ib.OEFFNEN]()
    assert len(s.fenster.angemeldet) == 1 and s.fenster.angemeldet[0].startswith("http://127.0.0.1:8095/start/")


class FalscheFensterliste:
    def __init__(self, adresse):
        self.adresse = adresse
        self.geladen = []

    def get_current_url(self):
        return self.adresse

    def load_url(self, url):
        self.geladen.append(url)


def test_nach_abmelden_meldet_der_start_link_wieder_an(monkeypatch):
    haupt = FalscheFensterliste(ADRESSE + "/anmelden?weiter=%2F")
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(windows=[haupt]))
    fe.anmelden_falls_noetig(ADRESSE + "/start/abc")
    assert haupt.geladen == [ADRESSE + "/start/abc"]
    haupt.adresse = ADRESSE + "/reisen/neu"  # mitten in der Arbeit: nichts verändern
    fe.anmelden_falls_noetig(ADRESSE + "/start/abc")
    assert len(haupt.geladen) == 1
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(windows=[]))
    fe.anmelden_falls_noetig(ADRESSE + "/start/abc")  # kein Fenster: kein Fehler


def test_fehler_beim_start_als_fenster(app_start, monkeypatch):
    def kaputt(app):
        raise RuntimeError("Festplatte voll")
    monkeypatch.setattr(start_lokal, "server_anlegen", kaputt)
    assert start_lokal.main(["--app"]) == 1
    text, fehler = app_start.ib.meldungen[0]
    assert fehler and "ließ sich nicht starten" in text and "Festplatte voll" in text and "pauschpilot.log" in text
    assert "Festplatte voll" in (app_start.daten / start_lokal.PROTOKOLL).read_text(encoding="utf-8")


def test_ports_belegt_als_fenster(app_start, monkeypatch):
    monkeypatch.setattr(start_lokal, "server_anlegen", lambda app: (None, None))
    assert start_lokal.main(["--app"]) == 1
    text, fehler = app_start.ib.meldungen[0]
    assert fehler and "Ports 8091 bis 8100" in text


# ---------------------------------------------------------------- Bau (windows/paket_bauen.py)

def test_windows_bau_nur_noch_setup():
    """Seit 2.0.0 baut windows/paket_bauen.py nur noch das Setup – das Windows-ZIP und seine Dateien gibt es nicht mehr,
    alles fürs Setup ist da."""
    windows = Path(start_lokal.__file__).resolve().parent / "windows"
    bau = (windows / "paket_bauen.py").read_text(encoding="utf-8")
    for text in ("import zipfile", "--ohne-zip", "--setup", "LIESMICH", "PauschPilot starten.bat"):
        assert text not in bau, text
    assert "def bauen(quelle: Path, ziel: Path, cache: Path) -> Path:" in bau
    for name in ("PauschPilot starten.bat", "LIESMICH.txt"):
        assert not (windows / name).exists(), name
    for name in ("setup.nsi", "starter.c", "starter.rc", "starter.manifest", "PauschPilot.ico", "setup-bild.bmp",
                 "requirements-app.txt"):
        assert (windows / name).is_file(), name
