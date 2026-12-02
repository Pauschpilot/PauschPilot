r"""Baut PauschPilot für Windows: die Windows-App PauschPilot-Setup-X.Y.Z.exe (Setup, eigenes Fenster).
Das frühere Windows-Paket zum Entpacken (pauschpilot-X.Y.Z-windows.zip, bis Version 1.20.0) gibt es nicht mehr.

Aufruf (auf Linux, mit Internet für GitHub und PyPI):
    python windows/paket_bauen.py --quelle <Ordner mit dem Stand> --ziel <Ausgabeordner>

--quelle ist beim Veröffentlichen der geklonte GitHub-Stand vX.Y.Z. Ist er ein Git-Ordner, kommen nur Dateien mit,
die Git kennt bzw. nicht ignoriert (also kein __pycache__). Für .tar.zst braucht Python 3.12 das Paket „zstandard“.

Inhalt (Programmordner nach der Installation):
    PauschPilot.exe, PauschPilot.ico, LICENSE.txt
    app\       start_lokal.py und das Paket rk
    python\    Python für Windows (python-build-standalone) mit den Paketen aus requirements.txt und
               windows/requirements-app.txt (eigenes Fenster mit Microsoft Edge WebView2)
    Lizenzen\  Lizenztexte von Python, den mitgelieferten Bibliotheken und NSIS

PauschPilot.exe ist der Starter aus windows/starter.c (ohne C-Laufzeitbibliothek); verpackt wird mit NSIS nach
windows/setup.nsi. Installiert wird nur für den angemeldeten Benutzer nach %LOCALAPPDATA%\Programs\PauschPilot,
ohne Adminrechte. Dafür braucht der Bau mingw-w64 und NSIS (Ubuntu/Debian: sudo apt install gcc-mingw-w64-x86-64 nsis).

Python kommt von python-build-standalone, in derselben Python-Version wie im Container (python:3.12-slim).
Neue Ausgabe: unten STAND, PYTHON und die beiden Prüfsummen aus der Datei SHA256SUMS der Ausgabe eintragen
(https://github.com/astral-sh/python-build-standalone/releases).
"""
import argparse
import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

PYTHON = "3.12.16"
STAND = "20261201"
ADRESSE = "https://github.com/astral-sh/python-build-standalone/releases/download/{stand}/{datei}"
ARCHIVE = {
    # Python selbst (ohne Debug-Daten)
    "python": (f"cpython-{PYTHON}+{STAND}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
               "952f83b16f7e8023bac5e1c48dba9e4c1b9a14d63341eb5433c05869093acb97"),
    # Vollständige Ausgabe – daraus nur die Lizenztexte der mitgelieferten Bibliotheken
    "voll": (f"cpython-{PYTHON}+{STAND}-x86_64-pc-windows-msvc-pgo-full.tar.zst",
             "15398ece48353ca3f2486cbddc5d35c761a0cde4f9c33e425a517a31f0b483e9"),
}
# Lizenztexte aus python/licenses/ der vollständigen Ausgabe -> Name im Ordner „Lizenzen“
LIZENZEN = {
    "LICENSE.cpython.txt": "Python.txt",
    "LICENSE.openssl-3.txt": "OpenSSL.txt",
    "LICENSE.sqlite.txt": "SQLite.txt",
    "LICENSE.libffi.txt": "libffi.txt",
    "LICENSE.bzip2.txt": "bzip2.txt",
    "LICENSE.liblzma.txt": "liblzma.txt",
    "LICENSE.zlib.txt": "zlib.txt",
    "LICENSE.zlib-ng.txt": "zlib-ng.txt",
    "LICENSE.expat.txt": "Expat.txt",
    "LICENSE.mpdecimal.txt": "mpdecimal.txt",
    "LICENSE.libuuid.txt": "libuuid.txt",
}
# Teile von Python, die PauschPilot nicht braucht (Tk-Oberfläche, Tests, pip, Dateien zum Kompilieren)
WEGLASSEN = ["tcl", "include", "libs", "Scripts", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/turtle.py",
             "Lib/test", "Lib/ensurepip", "DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll"]
WEGLASSEN_MUSTER = ["DLLs/_test*.pyd", "DLLs/_ctypes_test.pyd", "Lib/site-packages/pip", "Lib/site-packages/pip-*"]
APP = ["start_lokal.py", "rk/"]  # Dateien bzw. Ordner (mit /) aus der Quelle für den Ordner app

# Setup: Werkzeuge (mingw-w64 für PauschPilot.exe, NSIS für das Setup) und der Lizenztext von NSIS, der mit der
# Deinstallation (ein NSIS-Programm) in den Ordner Lizenzen kommt
WERKZEUGE = {"gcc": "x86_64-w64-mingw32-gcc", "windres": "x86_64-w64-mingw32-windres", "makensis": "makensis"}
NSIS_LIZENZ = ["/usr/share/doc/nsis/copyright", "/usr/share/nsis/COPYING", "/usr/local/share/nsis/COPYING"]
APP_PAKETE = "windows/requirements-app.txt"  # eigenes Fenster (nicht auf dem Server)
QUELLPAKETE = ("proxy_tools",)  # gibt es nur als Quellpaket (reines Python) – pip baut daraus das Paket
# Stellen in pywebview, auf die sich rk/fenster.py verlässt – fehlt eine, bricht der Bau ab (Update prüfen)
PYWEBVIEW_STELLEN = {
    "webview/platforms/edgechromium.py": ["class EdgeChrome", "def on_webview_ready(self, sender, args)",
                                          "def on_new_window_request(self, sender, args)",
                                          "NewWindowRequested += self.on_new_window_request",
                                          "+= self.on_webview_ready"],
    "webview/platforms/winforms.py": ["renderer = 'edgechromium'"],
    "webview/__init__.py": ["'ALLOW_DOWNLOADS'", "'OPEN_EXTERNAL_LINKS_IN_BROWSER'", "storage_path", "icon"],
}


def fehler(text: str):
    print(f"\nFEHLER: {text}\n", file=sys.stderr)
    sys.exit(1)


def angaben(quelle: Path) -> dict:
    """VERSION, URHEBER und KONTAKT aus rk/__init__.py (dort stehen sie nur einmal)."""
    baum = ast.parse((quelle / "rk" / "__init__.py").read_text(encoding="utf-8"))
    werte = {}
    for knoten in baum.body:
        if isinstance(knoten, ast.Assign) and len(knoten.targets) == 1 and isinstance(knoten.targets[0], ast.Name):
            name = knoten.targets[0].id
            if name in ("VERSION", "URHEBER", "KONTAKT"):
                werte[name] = ast.literal_eval(knoten.value)
    if set(werte) != {"VERSION", "URHEBER", "KONTAKT"}:
        fehler("VERSION, URHEBER oder KONTAKT in rk/__init__.py nicht gefunden.")
    return werte


def laden(art: str, cache: Path) -> Path:
    datei, pruefsumme = ARCHIVE[art]
    ziel = cache / datei
    if not ziel.exists():
        cache.mkdir(parents=True, exist_ok=True)
        print(f"Lade {datei} ...", flush=True)
        teil = ziel.with_suffix(ziel.suffix + ".teil")
        with urllib.request.urlopen(ADRESSE.format(stand=STAND, datei=datei.replace("+", "%2B")), timeout=120) as r, \
                open(teil, "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(teil, ziel)
    h = hashlib.sha256()
    with open(ziel, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != pruefsumme:
        ziel.unlink()
        fehler(f"Prüfsumme von {datei} stimmt nicht – Datei gelöscht. Bitte noch einmal starten.")
    return ziel


def _zstd_leser(f):
    try:
        from compression import zstd  # ab Python 3.14
        return zstd.ZstdFile(f)
    except ImportError:
        pass
    try:
        import zstandard
    except ImportError:
        fehler("Zum Auspacken der Lizenztexte fehlt das Paket „zstandard“: python -m pip install zstandard")
    return zstandard.ZstdDecompressor().stream_reader(f)


def lizenzen_holen(archiv: Path, ziel: Path) -> None:
    ziel.mkdir(parents=True)
    gefunden = set()
    with open(archiv, "rb") as f, tarfile.open(fileobj=_zstd_leser(f), mode="r|") as tar:
        for eintrag in tar:
            name = eintrag.name.removeprefix("python/licenses/")
            if eintrag.isfile() and name in LIZENZEN:
                (ziel / LIZENZEN[name]).write_bytes(tar.extractfile(eintrag).read())
                gefunden.add(name)
    if gefunden != set(LIZENZEN):
        fehler(f"Lizenztexte fehlen in {archiv.name}: {', '.join(sorted(set(LIZENZEN) - gefunden))}")


def python_auspacken(archiv: Path, ziel: Path) -> None:
    with tarfile.open(archiv, "r:gz") as tar:
        tar.extractall(ziel.parent, filter="data")
    if not (ziel / "python.exe").is_file():
        fehler("python.exe fehlt im Python-Archiv.")
    for rel in WEGLASSEN:
        pfad = ziel / rel
        if pfad.is_dir():
            shutil.rmtree(pfad)
        elif pfad.exists():
            pfad.unlink()
    for muster in WEGLASSEN_MUSTER:
        for pfad in ziel.glob(muster):
            shutil.rmtree(pfad) if pfad.is_dir() else pfad.unlink()


def pakete_installieren(anforderungen: Path, site: Path, quellpakete: tuple = ()) -> None:
    """Pakete aus einer requirements-Datei als fertige Windows-Pakete (Wheels) für genau diese Python-Version.
    quellpakete: reine Python-Pakete, die es nur als Quellpaket gibt – pip baut daraus das Paket."""
    kurz = "".join(PYTHON.split(".")[:2])
    befehl = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-input",
              "--no-deps", "--only-binary=:all:", *[f"--no-binary={name}" for name in quellpakete],
              "--platform", "win_amd64", "--implementation", "cp",
              "--python-version", ".".join(PYTHON.split(".")[:2]), "--abi", f"cp{kurz}",
              "--target", str(site), "-r", str(anforderungen)]
    if subprocess.run(befehl).returncode != 0:
        fehler(f"Die Pakete aus {anforderungen.name} ließen sich nicht laden.")
    shutil.rmtree(site / "bin", ignore_errors=True)  # Startskripte für Linux, unter Windows nutzlos
    for name in quellpakete:  # aus dem Quellpaket gebaut: muss reines Python sein
        for datei in site.glob(f"{name}-*.dist-info/WHEEL"):
            if "py3-none-any" not in datei.read_text(encoding="utf-8"):
                fehler(f"{name} ist kein reines Python-Paket.")
    # Prüfen: jedes Paket aus der Datei ist in genau der Version da
    vorhanden = {p.name.lower() for p in site.glob("*.dist-info")}
    for zeile in anforderungen.read_text(encoding="utf-8").splitlines():
        zeile = zeile.split("#")[0].strip()
        if not zeile:
            continue
        name, version = zeile.split("==")
        erwartet = f"{name.strip().replace('-', '_').lower()}-{version.strip()}.dist-info"
        if erwartet not in vorhanden:
            fehler(f"{zeile} fehlt nach der Installation.")


def pywebview_pruefen(site: Path) -> None:
    """rk/fenster.py ändert zwei Methoden von pywebview – passt die geladene Version noch dazu?"""
    for datei, stellen in PYWEBVIEW_STELLEN.items():
        try:
            text = (site / datei).read_text(encoding="utf-8")
        except OSError:
            fehler(f"pywebview: {datei} fehlt.")
        for stelle in stellen:
            if stelle not in text:
                fehler(f"pywebview: In {datei} fehlt „{stelle}“ – rk/fenster.py an die neue Version anpassen.")


def dateien(quelle: Path, eintraege: list[str]) -> list[Path]:
    """Dateien der Quelle (relativ). Im Git-Ordner nur, was Git kennt oder nicht ignoriert."""
    if (quelle / ".git").exists():
        ausgabe = subprocess.run(["git", "-C", str(quelle), "ls-files", "--cached", "--others", "--exclude-standard",
                                  "-z", "--", *eintraege], capture_output=True, check=True).stdout
        liste = [Path(n) for n in ausgabe.decode("utf-8").split("\0") if n]
        return sorted(p for p in liste if (quelle / p).is_file())
    liste = []
    for e in eintraege:
        p = quelle / e
        liste += [f.relative_to(quelle) for f in p.rglob("*") if f.is_file()] if p.is_dir() else [Path(e)]
    return sorted(p for p in liste if "__pycache__" not in p.parts and p.suffix != ".pyc")


def zeitstempel(quelle: Path) -> float:
    """Zeit des letzten Commits (dann haben die Dateien aus demselben Stand dieselben Zeiten), sonst jetzt."""
    try:
        ausgabe = subprocess.run(["git", "-C", str(quelle), "log", "-1", "--format=%ct"], capture_output=True,
                                 check=True, text=True).stdout.strip()
        return float(ausgabe)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return time.time()


def windows_text(daten: bytes, bom: bool = False) -> bytes:
    text = daten.decode("utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    return ("﻿" if bom else "").encode("utf-8") + text.encode("utf-8")


def bauen(quelle: Path, ziel: Path, cache: Path) -> Path:
    werte = angaben(quelle)
    version = werte["VERSION"]
    ordner = f"PauschPilot-{version}"
    python_archiv = laden("python", cache)
    voll_archiv = laden("voll", cache)
    with tempfile.TemporaryDirectory() as tmp:
        bau = Path(tmp) / ordner
        bau.mkdir()
        print("Packe Python aus ...", flush=True)
        python_auspacken(python_archiv, bau / "python")
        lizenzen_holen(voll_archiv, bau / "Lizenzen")
        print("Lade die Pakete aus requirements.txt (Windows) ...", flush=True)
        pakete_installieren(quelle / "requirements.txt", bau / "python" / "Lib" / "site-packages")
        print("Lade die Pakete für das Fenster der Windows-App ...", flush=True)
        ordner_app = Path(tmp) / "app-pakete"
        pakete_installieren(quelle / APP_PAKETE, ordner_app, QUELLPAKETE)
        app_pakete = {f"python/Lib/site-packages/{f.relative_to(ordner_app).as_posix()}": f
                      for f in sorted(ordner_app.rglob("*")) if f.is_file() and "__pycache__" not in f.parts}
        pywebview_pruefen(ordner_app)

        inhalt = {}  # Name im Programmordner -> Bytes (für Textdateien angepasst) oder Pfad
        for rel in dateien(quelle, APP):
            inhalt[f"app/{rel.as_posix()}"] = quelle / rel
        for f in sorted(bau.rglob("*")):
            if f.is_file():
                inhalt[f.relative_to(bau).as_posix()] = f
        inhalt["LICENSE.txt"] = windows_text((quelle / "LICENSE").read_bytes())
        for name in list(inhalt):
            if name.startswith("Lizenzen/"):
                inhalt[name] = windows_text(Path(inhalt[name]).read_bytes())

        if not any(n == "app/start_lokal.py" for n in inhalt) or not any(n == "app/rk/__init__.py" for n in inhalt):
            fehler("start_lokal.py oder rk/ fehlt in der Quelle.")
        # Syntax der App mit Python prüfen (gleiche Hauptversion wie im Paket ist am aussagekräftigsten)
        for name, wert in inhalt.items():
            if name.startswith("app/") and name.endswith(".py"):
                compile(Path(wert).read_bytes(), name, "exec")

        ziel.mkdir(parents=True, exist_ok=True)
        sekunden = max(zeitstempel(quelle), 315532800)  # Dateizeiten nicht vor 1980
        return setup_erstellen(quelle, ziel, {**inhalt, **app_pakete}, werte, Path(tmp), sekunden)


def melden(datei: Path, art: str) -> None:
    h = hashlib.sha256(datei.read_bytes()).hexdigest()
    print(f"\nFertig: {datei}\n  {art}, {datei.stat().st_size / 1024 / 1024:.1f} MB, Python {PYTHON}\n"
          f"  SHA-256: {h}", flush=True)


# ---------------------------------------------------------------- Windows-App (Setup)

def werkzeug(name: str) -> str:
    pfad = shutil.which(WERKZEUGE[name])
    if not pfad:
        fehler(f"Für das Setup fehlt {WERKZEUGE[name]} (Ubuntu/Debian: sudo apt install gcc-mingw-w64-x86-64 nsis).")
    return pfad


def versionsteile(version: str) -> list[int]:
    """"1.20.0" -> [1, 20, 0, 0] für die Versionsangaben in PauschPilot.exe und im Setup."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fehler(f"Versionsnummer {version!r} hat nicht die Form X.Y.Z.")
    return [int(t) for t in version.split(".")] + [0]


def starter_rc(vorlage: str, werte: dict) -> str:
    """windows/starter.rc mit Version und Urheber."""
    teile = versionsteile(werte["VERSION"])
    for platzhalter, wert in {"{VERSION_KOMMA}": ",".join(map(str, teile)), "{VERSION}": werte["VERSION"],
                              "{JAHR}": werte["URHEBER"]["jahr"], "{URHEBER}": werte["URHEBER"]["name"]}.items():
        vorlage = vorlage.replace(platzhalter, wert)
    if re.search(r"\{[A-Z_]+\}", vorlage):
        fehler("In starter.rc ist ein Platzhalter übrig geblieben.")
    return vorlage


def starter_bauen(quelle: Path, werte: dict, arbeit: Path) -> Path:
    """PauschPilot.exe aus windows/starter.c – ohne C-Laufzeitbibliothek, mit Symbol, Versionsangaben und Manifest."""
    arbeit.mkdir()
    for name in ("starter.c", "starter.manifest", "PauschPilot.ico"):
        shutil.copy2(quelle / "windows" / name, arbeit / name)
    vorlage = (quelle / "windows" / "starter.rc").read_text(encoding="utf-8")
    (arbeit / "starter.rc").write_text(starter_rc(vorlage, werte), encoding="utf-8")
    print("Baue PauschPilot.exe ...", flush=True)
    subprocess.run([werkzeug("windres"), "starter.rc", "-O", "coff", "-o", "starter.res"], cwd=arbeit, check=True)
    subprocess.run([werkzeug("gcc"), "-Os", "-s", "-Wall", "-nostdlib", "-ffreestanding", "-fno-stack-protector",
                    "-fno-asynchronous-unwind-tables", "-fno-tree-loop-distribute-patterns", "-mno-stack-arg-probe",
                    "-Wl,--subsystem,windows", "-Wl,-e,starten", "-Wl,--no-insert-timestamp",
                    "starter.c", "starter.res", "-lkernel32", "-luser32", "-o", "PauschPilot.exe"],
                   cwd=arbeit, check=True)
    return arbeit / "PauschPilot.exe"


def vorkompilieren(bau: Path) -> None:
    """Python-Dateien der App und der Pakete schon beim Bau übersetzen (__pycache__) – sonst macht das Python beim
    ersten Start, und der dauert länger. Geht nur mit derselben Python-Hauptversion wie im Paket; sonst übernimmt es
    wie bisher der erste Start."""
    if ".".join(map(str, sys.version_info[:2])) != ".".join(PYTHON.split(".")[:2]):
        print(f"Hinweis: Bau mit Python {sys.version.split()[0]} statt {PYTHON} – ohne Vorübersetzen.", flush=True)
        return
    print("Übersetze die Python-Dateien vorab ...", flush=True)
    ordner = [str(bau / "app"), str(bau / "python" / "Lib" / "site-packages")]
    ergebnis = subprocess.run([sys.executable, "-m", "compileall", "-q", "-j", "0", *ordner])
    if ergebnis.returncode != 0:  # einzelne Dateien, die nie geladen werden (z. B. Beispiele), dürfen scheitern
        print("Hinweis: Nicht alle Python-Dateien ließen sich vorab übersetzen.", flush=True)


def setup_erstellen(quelle: Path, ziel: Path, inhalt: dict, werte: dict, tmp: Path, sekunden: float) -> Path:
    """PauschPilot-Setup-X.Y.Z.exe: App, Python mit Paketen und Lizenzen, dazu PauschPilot.exe und das Symbol."""
    version = werte["VERSION"]
    makensis = werkzeug("makensis")
    nsis_lizenz = next((Path(p) for p in NSIS_LIZENZ if Path(p).is_file()), None)
    if nsis_lizenz is None:
        fehler("Den Lizenztext von NSIS nicht gefunden (gesucht: " + ", ".join(NSIS_LIZENZ) + ").")
    if "python/pythonw.exe" not in inhalt:
        fehler("pythonw.exe fehlt im Python-Archiv – ohne sie zeigt die Windows-App ein Konsolenfenster.")
    dateien_setup = dict(inhalt)
    dateien_setup["PauschPilot.exe"] = starter_bauen(quelle, werte, tmp / "starter")
    dateien_setup["PauschPilot.ico"] = quelle / "windows" / "PauschPilot.ico"
    dateien_setup["Lizenzen/NSIS.txt"] = windows_text(nsis_lizenz.read_bytes())

    bau = tmp / "setup"
    for name in sorted(dateien_setup):
        wert = dateien_setup[name]
        daten = wert if isinstance(wert, bytes) else Path(wert).read_bytes()
        datei = bau / name
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_bytes(daten)
        os.utime(datei, (sekunden, sekunden))  # gleicher Stand, gleiche Zeiten (NSIS übernimmt sie)
    vorkompilieren(bau)
    groesse = sum(f.stat().st_size for f in bau.rglob("*") if f.is_file())

    setup = ziel / f"PauschPilot-Setup-{version}.exe"
    teil = ziel / f"PauschPilot-Setup-{version}.teil"
    angaben_nsis = {"VERSION": version, "VERSION4": ".".join(map(str, versionsteile(version))), "QUELLE": bau.as_posix(),
                    "BILD": (quelle / "windows" / "setup-bild.bmp").as_posix(), "AUSGABE": teil.as_posix(),
                    "URHEBER": werte["URHEBER"]["name"], "JAHR": werte["URHEBER"]["jahr"],
                    "WEBSITE": werte["KONTAKT"]["website"], "EMAIL": werte["KONTAKT"]["email"],
                    "GROESSE_KB": str(groesse // 1024 + 1)}
    print("Baue das Setup (NSIS) ...", flush=True)
    befehl = [makensis, "-V2", "-WX", "-INPUTCHARSET", "UTF8", *[f"-D{k}={v}" for k, v in angaben_nsis.items()],
              str(quelle / "windows" / "setup.nsi")]
    if subprocess.run(befehl).returncode != 0:
        teil.unlink(missing_ok=True)
        fehler("NSIS konnte das Setup nicht bauen.")
    os.replace(teil, setup)
    melden(setup, f"Setup, {len(dateien_setup)} Dateien")
    return setup


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(description="Windows-App von PauschPilot bauen (PauschPilot-Setup-X.Y.Z.exe)")
    parser.add_argument("--quelle", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="Ordner mit dem PauschPilot-Stand (Standard: dieses Repo)")
    parser.add_argument("--ziel", type=Path, default=Path.cwd(), help="Ordner für das Setup (Standard: aktueller Ordner)")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "pauschpilot-windows-cache",
                        help="Ordner für die geladenen Python-Archive")
    args = parser.parse_args(argumente)
    bauen(args.quelle.resolve(), args.ziel.resolve(), args.cache.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
