"""Windows-App: Steuerung im Hintergrund und – falls PauschPilot kein eigenes Fenster öffnen kann – ein Symbol im
Infobereich der Taskleiste (unten rechts an der Uhr). Nur mit ctypes, ohne zusätzliche Pakete. Gestartet wird es von
start_lokal.py --app (PauschPilot.exe aus dem Setup); das eigene Fenster selbst steht in rk/fenster.py.

* Unsichtbares Steuerfenster der Klasse FENSTERKLASSE. Darüber findet das Setup ein laufendes PauschPilot und schickt
  ihm WM_CLOSE – das beendet PauschPilot. Ein zweiter Start schickt ZEIGEN (zeigen_lassen) – dann kommt das offene
  Fenster nach vorn (nach_vorne) bzw. öffnet sich der Browser. Beim Abmelden oder Herunterfahren von Windows endet
  PauschPilot ebenfalls sauber.
* Mit Symbol (mit_symbol bzw. symbol_einblenden): Linksklick öffnet PauschPilot, Rechtsklick zeigt das Menü
  (EINTRAEGE). Startet der Explorer neu (Taskleiste kurz weg), legt sich das Symbol neu an.
* Dazu Meldungen und Fragen als kleine Windows-Fenster (meldung, frage) – die App hat kein Konsolenfenster – und
  einzige_instanz, damit ein schneller Doppelklick nicht zwei PauschPilots startet.

Nur unter Windows nutzbar. Ohne Windows lässt sich das Modul importieren (für die Tests), aber nicht benutzen.
"""
import ctypes
import sys
import threading
import time
import traceback
import types
from ctypes import wintypes as w

TITEL = "PauschPilot"
FENSTERKLASSE = "PauschPilotApp"  # steht auch in windows/setup.nsi
OEFFNEN, ORDNER, BEENDEN = 1, 2, 3
# Menü beim Rechtsklick: (Befehl, Text); (None, None) ist ein Trennstrich. OEFFNEN ist fett (wie der Linksklick).
EINTRAEGE = [(OEFFNEN, "PauschPilot öffnen"), (ORDNER, "Datenordner öffnen"), (None, None), (BEENDEN, "Beenden")]
DOPPELKLICK = 1.0  # Sekunden: ein Doppelklick auf das Symbol öffnet den Browser nur einmal

# Windows-Konstanten
WM_NULL, WM_DESTROY, WM_CLOSE, WM_QUERYENDSESSION, WM_ENDSESSION = 0x0000, 0x0002, 0x0010, 0x0011, 0x0016
WM_LBUTTONUP, WM_RBUTTONUP, WM_USER = 0x0202, 0x0205, 0x0400
RUECKRUF = WM_USER + 1  # Nachricht, die das Symbol bei Mausklicks an das Fenster schickt
ZEIGEN = WM_USER + 2  # von einem zweiten Start: PauschPilot nach vorn holen
EINBLENDEN = WM_USER + 3  # Symbol an der Uhr nachträglich zeigen (kein eigenes Fenster möglich)
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x01, 0x02, 0x04
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x0002, 0x0080, 0x0100
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
SM_CXSMICON, SM_CYSMICON = 49, 50
IDI_APPLICATION = 32512
MB_YESNO, MB_ICONERROR, MB_ICONQUESTION, MB_ICONINFORMATION = 0x04, 0x10, 0x20, 0x40
MB_DEFBUTTON2, MB_SETFOREGROUND = 0x0100, 0x10000
IDYES = 6
ERROR_ALREADY_EXISTS = 183
ASFW_ANY = 0xFFFFFFFF
SW_RESTORE = 9
SPI_GETWORKAREA = 0x0030

_api = None
_mutexe = []  # Griffe der Mutexe – bleiben offen, bis PauschPilot endet


def strukturen() -> types.SimpleNamespace:
    """Die Windows-Strukturen (lassen sich überall anlegen, auch in den Tests)."""
    class GUID(ctypes.Structure):
        _fields_ = [("Data1", w.DWORD), ("Data2", w.WORD), ("Data3", w.WORD), ("Data4", w.BYTE * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
                    ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
                    ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
                    ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                    ("guidItem", GUID), ("hBalloonIcon", w.HICON)]

    return types.SimpleNamespace(NOTIFYICONDATAW=NOTIFYICONDATAW, MSG=w.MSG, POINT=w.POINT)


def _windows() -> types.SimpleNamespace:
    """Die benötigten Windows-Funktionen, beim ersten Aufruf geladen."""
    global _api
    if _api is not None:
        return _api
    if sys.platform != "win32":
        raise OSError("Das Symbol an der Uhr gibt es nur unter Windows.")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                    ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
                    ("lpszClassName", w.LPCWSTR)]

    s = strukturen()

    def f(dll, name, ergebnis, *argumente):
        funktion = getattr(dll, name)
        funktion.restype = ergebnis
        funktion.argtypes = argumente
        return funktion

    i = ctypes.c_int
    _api = types.SimpleNamespace(
        WNDPROC=WNDPROC, WNDENUMPROC=WNDENUMPROC, WNDCLASSW=WNDCLASSW, NOTIFYICONDATAW=s.NOTIFYICONDATAW, MSG=s.MSG,
        POINT=s.POINT, RECT=w.RECT,
        RegisterClassW=f(user32, "RegisterClassW", w.ATOM, ctypes.POINTER(WNDCLASSW)),
        CreateWindowExW=f(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, i, i, i, i,
                          w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID),
        DefWindowProcW=f(user32, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
        DestroyWindow=f(user32, "DestroyWindow", w.BOOL, w.HWND),
        PostQuitMessage=f(user32, "PostQuitMessage", None, i),
        GetMessageW=f(user32, "GetMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT),
        TranslateMessage=f(user32, "TranslateMessage", w.BOOL, ctypes.POINTER(w.MSG)),
        DispatchMessageW=f(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(w.MSG)),
        PostMessageW=f(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
        RegisterWindowMessageW=f(user32, "RegisterWindowMessageW", w.UINT, w.LPCWSTR),
        LoadImageW=f(user32, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, i, i, w.UINT),
        LoadIconW=f(user32, "LoadIconW", w.HICON, w.HINSTANCE, ctypes.c_void_p),
        DestroyIcon=f(user32, "DestroyIcon", w.BOOL, w.HICON),
        GetSystemMetrics=f(user32, "GetSystemMetrics", i, i),
        CreatePopupMenu=f(user32, "CreatePopupMenu", w.HMENU),
        AppendMenuW=f(user32, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR),
        SetMenuDefaultItem=f(user32, "SetMenuDefaultItem", w.BOOL, w.HMENU, w.UINT, w.UINT),
        TrackPopupMenu=f(user32, "TrackPopupMenu", i, w.HMENU, w.UINT, i, i, i, w.HWND, ctypes.c_void_p),
        DestroyMenu=f(user32, "DestroyMenu", w.BOOL, w.HMENU),
        GetCursorPos=f(user32, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT)),
        SetForegroundWindow=f(user32, "SetForegroundWindow", w.BOOL, w.HWND),
        MessageBoxW=f(user32, "MessageBoxW", i, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT),
        SetProcessDPIAware=f(user32, "SetProcessDPIAware", w.BOOL),
        FindWindowW=f(user32, "FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR),
        AllowSetForegroundWindow=f(user32, "AllowSetForegroundWindow", w.BOOL, w.DWORD),
        EnumWindows=f(user32, "EnumWindows", w.BOOL, WNDENUMPROC, w.LPARAM),
        GetWindowThreadProcessId=f(user32, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)),
        IsWindowVisible=f(user32, "IsWindowVisible", w.BOOL, w.HWND),
        IsIconic=f(user32, "IsIconic", w.BOOL, w.HWND),
        ShowWindow=f(user32, "ShowWindow", w.BOOL, w.HWND, i),
        SystemParametersInfoW=f(user32, "SystemParametersInfoW", w.BOOL, w.UINT, w.UINT, ctypes.c_void_p, w.UINT),
        GetDpiForSystem=f(user32, "GetDpiForSystem", w.UINT),
        GetCurrentProcessId=f(kernel32, "GetCurrentProcessId", w.DWORD),
        Shell_NotifyIconW=f(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(s.NOTIFYICONDATAW)),
        GetModuleHandleW=f(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR),
        CreateMutexW=f(kernel32, "CreateMutexW", w.HANDLE, ctypes.c_void_p, w.BOOL, w.LPCWSTR),
    )
    return _api


def scharf_darstellen() -> None:
    """Fenster und Symbol bei Bildschirmskalierung (z. B. 150 %) scharf statt verschwommen."""
    try:
        _windows().SetProcessDPIAware()
    except (OSError, AttributeError):
        pass


def meldung(text: str, fehler: bool = False) -> None:
    symbol = MB_ICONERROR if fehler else MB_ICONINFORMATION
    _windows().MessageBoxW(None, text, TITEL, symbol | MB_SETFOREGROUND)


def frage(text: str) -> bool:
    """Ja/Nein-Frage; vorausgewählt ist „Nein“."""
    antwort = _windows().MessageBoxW(None, text, TITEL, MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_SETFOREGROUND)
    return antwort == IDYES


def einzige_instanz(name: str) -> bool:
    """True, wenn kein anderer Prozess unter diesem Namen läuft. Der Name gilt bis zum Ende dieses Prozesses."""
    api = _windows()
    griff = api.CreateMutexW(None, False, name)
    fehler = ctypes.get_last_error()
    if not griff:
        return True  # lieber starten als gar nicht
    _mutexe.append(griff)
    return fehler != ERROR_ALREADY_EXISTS


def zeigen_lassen() -> bool:
    """Zweiter Start: das schon laufende PauschPilot nach vorn holen. False, wenn keins gefunden wurde."""
    api = _windows()
    hwnd = api.FindWindowW(FENSTERKLASSE, None)
    if not hwnd:
        return False
    api.AllowSetForegroundWindow(ASFW_ANY)  # sonst darf das andere PauschPilot sein Fenster nicht nach vorn holen
    return bool(api.PostMessageW(hwnd, ZEIGEN, 0, 0))


def nach_vorne() -> bool:
    """Das oberste sichtbare Fenster dieses Prozesses (das PauschPilot-Fenster) zeigen und nach vorn holen."""
    api = _windows()
    eigener = api.GetCurrentProcessId()
    gefunden = []

    def pruefen(hwnd, _):
        prozess = w.DWORD()
        api.GetWindowThreadProcessId(hwnd, ctypes.byref(prozess))
        if prozess.value == eigener and api.IsWindowVisible(hwnd):
            gefunden.append(hwnd)
            return False  # Fenster kommen von oben nach unten – das erste reicht
        return True

    api.EnumWindows(api.WNDENUMPROC(pruefen), 0)
    if not gefunden:
        return False
    if api.IsIconic(gefunden[0]):
        api.ShowWindow(gefunden[0], SW_RESTORE)
    api.SetForegroundWindow(gefunden[0])
    return True


def arbeitsflaeche() -> tuple[int, int] | None:
    """Breite und Höhe des Bildschirms ohne Taskleiste in Bildpunkten wie bei 100 % Skalierung (für die Fenstergröße)."""
    try:
        api = _windows()
        flaeche = api.RECT()
        if not api.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(flaeche), 0):
            return None
        skala = (api.GetDpiForSystem() or 96) / 96
        return int((flaeche.right - flaeche.left) / skala), int((flaeche.bottom - flaeche.top) / skala)
    except (OSError, AttributeError):
        return None


class Infobereich:
    """Steuerfenster, auf Wunsch mit Symbol an der Uhr.

    aktionen: Befehl -> Funktion (OEFFNEN, ORDNER). beim_ende läuft genau einmal, bevor PauschPilot endet: nach
    „Beenden“, nach WM_CLOSE (Setup) oder beim Abmelden von Windows. Ablauf: anlegen(), dann ausfuehren() – das
    kehrt erst zurück, wenn PauschPilot beendet wurde –, oder beides in einem eigenen Faden mit im_hintergrund().
    schliessen() und symbol_einblenden() gehen aus jedem Faden.
    """

    def __init__(self, tipp: str, symbol_datei, aktionen: dict, beim_ende, mit_symbol: bool = True):
        self.tipp = tipp[:127]
        self.symbol_datei = str(symbol_datei) if symbol_datei else None
        self.aktionen = aktionen
        self.beim_ende = beim_ende
        self.mit_symbol = mit_symbol
        self.hwnd = None
        self._api = None
        self._symbol = None
        self._symbol_sichtbar = False
        self._eigenes_symbol = False
        self._taskleiste_neu = 0
        self._ende_gelaufen = False
        self._zuletzt_geoeffnet = 0.0

    # ------------------------------------------------------------ Anlegen und Nachrichtenschleife

    def anlegen(self) -> None:
        """Unsichtbares Fenster und Symbol anlegen – im Hauptfaden, vor ausfuehren()."""
        api = self._api = _windows()
        modul = api.GetModuleHandleW(None)
        self._fensterfunktion_c = api.WNDPROC(self._fensterfunktion)  # Verweis halten, sonst räumt Python sie weg
        klasse = self._klasse = api.WNDCLASSW()
        klasse.lpfnWndProc = self._fensterfunktion_c
        klasse.hInstance = modul
        klasse.lpszClassName = FENSTERKLASSE
        if not api.RegisterClassW(klasse):
            raise ctypes.WinError(ctypes.get_last_error())
        # Ein normales (nie gezeigtes) Fenster statt eines reinen Nachrichtenfensters: nur so kommt die Nachricht
        # „TaskbarCreated“ an, und das Setup findet es mit FindWindow.
        self.hwnd = api.CreateWindowExW(0, FENSTERKLASSE, TITEL, 0, 0, 0, 0, 0, None, None, modul, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._taskleiste_neu = api.RegisterWindowMessageW("TaskbarCreated")
        self._symbol = self._symbol_laden()
        if self.mit_symbol:
            self._symbol_anlegen()

    def im_hintergrund(self) -> threading.Thread:
        """Steuerfenster in einem eigenen Faden anlegen und betreiben (neben dem eigenen PauschPilot-Fenster)."""
        bereit, fehler = threading.Event(), []

        def laufen():
            try:
                self.anlegen()
            except Exception as ausnahme:
                fehler.append(ausnahme)
                return
            finally:
                bereit.set()
            self.ausfuehren()

        faden = threading.Thread(target=laufen, name="Steuerung", daemon=True)
        faden.start()
        bereit.wait(10)
        if fehler:
            raise fehler[0]
        return faden

    def symbol_einblenden(self) -> None:
        """Symbol an der Uhr nachträglich zeigen – aus jedem Faden."""
        self.mit_symbol = True
        if self.hwnd:
            self._api.PostMessageW(self.hwnd, EINBLENDEN, 0, 0)

    def ausfuehren(self) -> None:
        api = self._api
        nachricht = api.MSG()
        while api.GetMessageW(ctypes.byref(nachricht), None, 0, 0) > 0:
            api.TranslateMessage(ctypes.byref(nachricht))
            api.DispatchMessageW(ctypes.byref(nachricht))
        self._ende()
        if self._eigenes_symbol:
            api.DestroyIcon(self._symbol)

    def schliessen(self) -> None:
        """PauschPilot beenden – auch aus einem anderen Faden (z. B. wenn der Webserver ausfällt)."""
        if self.hwnd:
            self._api.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    # ------------------------------------------------------------ Symbol

    def _symbol_laden(self):
        api = self._api
        if self.symbol_datei:
            breite, hoehe = api.GetSystemMetrics(SM_CXSMICON), api.GetSystemMetrics(SM_CYSMICON)
            griff = api.LoadImageW(None, self.symbol_datei, IMAGE_ICON, breite, hoehe, LR_LOADFROMFILE)
            if griff:
                self._eigenes_symbol = True
                return griff
        return api.LoadIconW(None, IDI_APPLICATION)

    def _symbol_daten(self):
        daten = self._api.NOTIFYICONDATAW()
        daten.cbSize = ctypes.sizeof(daten)
        daten.hWnd = self.hwnd
        daten.uID = 1
        return daten

    def _symbol_zeigen(self) -> bool:
        daten = self._symbol_daten()
        daten.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        daten.uCallbackMessage = RUECKRUF
        daten.hIcon = self._symbol
        daten.szTip = self.tipp
        self._symbol_sichtbar = bool(self._api.Shell_NotifyIconW(NIM_ADD, ctypes.byref(daten)))
        return self._symbol_sichtbar

    def _symbol_anlegen(self) -> None:
        if not self._symbol_zeigen():
            print("Hinweis: Das Symbol an der Uhr ließ sich (noch) nicht anlegen – es erscheint, sobald die "
                  "Taskleiste bereit ist.", flush=True)

    def _symbol_entfernen(self) -> None:
        if self._symbol_sichtbar:
            self._api.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._symbol_daten()))
            self._symbol_sichtbar = False

    # ------------------------------------------------------------ Bedienung

    def _menue(self) -> None:
        api = self._api
        menue = api.CreatePopupMenu()
        try:
            for befehl, text in EINTRAEGE:
                if befehl is None:
                    api.AppendMenuW(menue, MF_SEPARATOR, 0, None)
                else:
                    api.AppendMenuW(menue, MF_STRING, befehl, text)
            api.SetMenuDefaultItem(menue, OEFFNEN, False)
            punkt = api.POINT()
            api.GetCursorPos(ctypes.byref(punkt))
            api.SetForegroundWindow(self.hwnd)  # sonst schließt sich das Menü nicht, wenn man daneben klickt
            befehl = api.TrackPopupMenu(menue, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, punkt.x, punkt.y, 0,
                                        self.hwnd, None)
            api.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            api.DestroyMenu(menue)
        if befehl:
            self._befehl(befehl)

    def _befehl(self, befehl: int) -> None:
        if befehl == BEENDEN:
            self._beenden()
            return
        if befehl == OEFFNEN:
            jetzt = time.monotonic()
            if jetzt - self._zuletzt_geoeffnet < DOPPELKLICK:
                return
            self._zuletzt_geoeffnet = jetzt
        self._aktion(befehl)

    def _aktion(self, befehl: int) -> None:
        aktion = self.aktionen.get(befehl)
        if aktion:
            try:
                aktion()
            except Exception:
                traceback.print_exc()

    def _beenden(self) -> None:
        """Symbol weg, Webserver anhalten, dann das Fenster schließen (beendet die Nachrichtenschleife)."""
        self._symbol_entfernen()
        self._ende()
        self._api.DestroyWindow(self.hwnd)

    def _ende(self) -> None:
        if self._ende_gelaufen:
            return
        self._ende_gelaufen = True
        try:
            self.beim_ende()
        except Exception:
            traceback.print_exc()

    def _fensterfunktion(self, hwnd, nachricht, wparam, lparam):
        try:
            if nachricht == RUECKRUF:
                maus = lparam & 0xFFFF
                if maus == WM_LBUTTONUP:
                    self._befehl(OEFFNEN)
                elif maus == WM_RBUTTONUP:
                    self._menue()
                return 0
            if nachricht == WM_CLOSE:  # „Beenden“ von außen, z. B. vom Setup vor dem Aktualisieren
                self._beenden()
                return 0
            if nachricht == ZEIGEN:  # zweiter Start
                self._aktion(OEFFNEN)
                return 0
            if nachricht == EINBLENDEN:
                self._symbol_anlegen()
                return 0
            if nachricht == WM_DESTROY:
                self._api.PostQuitMessage(0)
                return 0
            if nachricht == WM_QUERYENDSESSION:
                return 1
            if nachricht == WM_ENDSESSION:  # Windows meldet sich ab: danach kann der Prozess jederzeit enden
                if wparam:
                    self._symbol_entfernen()
                    self._ende()
                return 0
            if self._taskleiste_neu and nachricht == self._taskleiste_neu:
                if self.mit_symbol:
                    self._symbol_zeigen()
                return 0
        except Exception:  # nie eine Ausnahme an Windows zurückgeben
            traceback.print_exc()
        return self._api.DefWindowProcW(hwnd, nachricht, wparam, lparam)
