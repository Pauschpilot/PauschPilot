/* PauschPilot.exe - Starter der Windows-App (Setup, siehe setup.nsi).
 *
 * Startet aus dem eigenen Ordner ohne Konsolenfenster:
 *     python\pythonw.exe -I app\start_lokal.py --app [eigene Argumente, z. B. --passwort-zuruecksetzen]
 * und wartet, bis PauschPilot beendet ist (Symbol an der Uhr -> "Beenden"). Wird PauschPilot.exe selbst beendet,
 * etwa im Task-Manager, endet auch PauschPilot (Job-Objekt). Browser und Explorer, die PauschPilot oeffnet,
 * gehoeren nicht dazu und bleiben offen.
 *
 * Bewusst ohne C-Laufzeitbibliothek, nur mit Windows-Funktionen: So steckt kein fremder Code in der Datei.
 * Gebaut von windows/paket_bauen.py --setup (mingw-w64, siehe dort).
 */
#include <stddef.h>
#include <windows.h>

#define TITEL L"PauschPilot"

/* Den Compiler-Aufruf fuer das Nullen von Strukturen selbst bereitstellen (keine Laufzeitbibliothek) */
void *memset(void *ziel, int wert, size_t anzahl) {
    volatile unsigned char *p = ziel;
    while (anzahl--) *p++ = (unsigned char)wert;
    return ziel;
}

static void fehler(const WCHAR *text) {
    MessageBoxW(NULL, text, TITEL, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
    ExitProcess(1);
}

static size_t laenge(const WCHAR *text) {
    size_t n = 0;
    while (text[n]) n++;
    return n;
}

static WCHAR *anhaengen(WCHAR *ziel, const WCHAR *text) {
    while (*text) *ziel++ = *text++;
    *ziel = 0;
    return ziel;
}

static void *speicher(size_t zeichen) {
    void *p = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, zeichen * sizeof(WCHAR));
    if (!p) fehler(L"Zu wenig Arbeitsspeicher, um PauschPilot zu starten.");
    return p;
}

/* Was nach dem Programmnamen auf der Befehlszeile steht - unveraendert weitergeben */
static const WCHAR *argumente(const WCHAR *zeile) {
    if (*zeile == L'"') {
        zeile++;
        while (*zeile && *zeile != L'"') zeile++;
        if (*zeile == L'"') zeile++;
    } else {
        while (*zeile && *zeile != L' ' && *zeile != L'\t') zeile++;
    }
    while (*zeile == L' ' || *zeile == L'\t') zeile++;
    return zeile;
}

void starten(void) {
    const DWORD platz = 32768;
    WCHAR *ordner = speicher(platz);
    DWORD n = GetModuleFileNameW(NULL, ordner, platz);
    if (n == 0 || n >= platz) fehler(L"PauschPilot findet seinen Programmordner nicht.");
    WCHAR *ende = ordner + n;  /* Dateinamen abschneiden: ordner endet danach auf "\" */
    while (ende > ordner && ende[-1] != L'\\') ende--;
    *ende = 0;

    WCHAR *python = speicher(laenge(ordner) + 32);
    anhaengen(anhaengen(python, ordner), L"python\\pythonw.exe");
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES)
        fehler(L"PauschPilot ist nicht vollständig installiert (python\\pythonw.exe fehlt).\n\n"
               L"Bitte das Setup von pauschpilot.de noch einmal ausführen.");

    const WCHAR *rest = argumente(GetCommandLineW());
    WCHAR *befehl = speicher(2 * laenge(ordner) + laenge(rest) + 96);
    WCHAR *e = anhaengen(befehl, L"\"");
    e = anhaengen(e, python);
    e = anhaengen(e, L"\" -I \"");
    e = anhaengen(e, ordner);
    e = anhaengen(e, L"app\\start_lokal.py\" --app");
    if (*rest) {
        e = anhaengen(e, L" ");
        anhaengen(e, rest);
    }

    /* Endet PauschPilot.exe, endet auch Python. Was Python startet (Browser), bleibt davon unberuehrt. */
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION grenzen;
        memset(&grenzen, 0, sizeof grenzen);
        grenzen.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &grenzen, sizeof grenzen);
    }

    STARTUPINFOW start;
    PROCESS_INFORMATION prozess;
    memset(&start, 0, sizeof start);
    memset(&prozess, 0, sizeof prozess);
    start.cb = sizeof start;
    if (!CreateProcessW(python, befehl, NULL, NULL, FALSE, CREATE_SUSPENDED, NULL, ordner, &start, &prozess))
        fehler(L"PauschPilot ließ sich nicht starten.\n\n"
               L"Bitte das Setup von pauschpilot.de noch einmal ausführen.");
    if (job) AssignProcessToJobObject(job, prozess.hProcess);
    ResumeThread(prozess.hThread);
    CloseHandle(prozess.hThread);
    WaitForSingleObject(prozess.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(prozess.hProcess, &code);
    ExitProcess(code);
}
