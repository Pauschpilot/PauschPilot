r"""Baut das Windows-Paket von PauschPilot: pauschpilot-X.Y.Z-windows.zip (zum Entpacken, ohne Installation).

Aufruf (auf Linux oder Windows, mit Internet für GitHub und PyPI):
    python windows/paket_bauen.py --quelle <Ordner mit dem Stand> --ziel <Ausgabeordner>

--quelle ist beim Veröffentlichen der geklonte GitHub-Stand vX.Y.Z. Ist er ein Git-Ordner, kommen nur Dateien mit,
die Git kennt bzw. nicht ignoriert (also kein __pycache__). Für .tar.zst braucht Python 3.12 das Paket „zstandard“.

Inhalt (Ordner PauschPilot-X.Y.Z im ZIP):
    PauschPilot starten.bat, PauschPilot Passwort zuruecksetzen.bat, LIESMICH.txt, LICENSE.txt
    app\       start_lokal.py und das Paket rk
    python\    Python für Windows (python-build-standalone) mit den Paketen aus requirements.txt
    Lizenzen\  Lizenztexte von Python und den mitgelieferten Bibliotheken

Python kommt von python-build-standalone, in derselben Python-Version wie im Container (python:3.12-slim).
Neue Ausgabe: unten STAND, PYTHON und die beiden Prüfsummen aus der Datei SHA256SUMS der Ausgabe eintragen
(https://github.com/astral-sh/python-build-standalone/releases).
"""
import argparse
import ast
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

PYTHON = "3.12.16"
STAND = "20261124"
ADRESSE = "https://github.com/astral-sh/python-build-standalone/releases/download/{stand}/{datei}"
ARCHIVE = {
    # Python selbst (ohne Debug-Daten)
    "python": (f"cpython-{PYTHON}+{STAND}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
               "96694b50dcfde13d56e40346ddaa552a9cd650290e9b933cecf83c1d82226960"),
    # Vollständige Ausgabe – daraus nur die Lizenztexte der mitgelieferten Bibliotheken
    "voll": (f"cpython-{PYTHON}+{STAND}-x86_64-pc-windows-msvc-pgo-full.tar.zst",
             "16254f10d0a114146380da2448fae3afca8156e9e03ba620fe2c355e60144014"),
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
TEXTDATEIEN = (".bat", ".txt")  # bekommen Windows-Zeilenenden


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


def pakete_installieren(quelle: Path, site: Path) -> None:
    """Pakete aus requirements.txt als fertige Windows-Pakete (Wheels) für genau diese Python-Version."""
    kurz = "".join(PYTHON.split(".")[:2])
    befehl = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-input",
              "--no-deps", "--only-binary=:all:", "--platform", "win_amd64", "--implementation", "cp",
              "--python-version", ".".join(PYTHON.split(".")[:2]), "--abi", f"cp{kurz}",
              "--target", str(site), "-r", str(quelle / "requirements.txt")]
    if subprocess.run(befehl).returncode != 0:
        fehler("Die Pakete aus requirements.txt ließen sich nicht laden.")
    shutil.rmtree(site / "bin", ignore_errors=True)  # Startskripte für Linux, unter Windows nutzlos
    # Prüfen: jedes Paket aus requirements.txt ist in genau der Version da
    vorhanden = {p.name.lower() for p in site.glob("*.dist-info")}
    for zeile in (quelle / "requirements.txt").read_text(encoding="utf-8").splitlines():
        zeile = zeile.split("#")[0].strip()
        if not zeile:
            continue
        name, version = zeile.split("==")
        erwartet = f"{name.strip().replace('-', '_').lower()}-{version.strip()}.dist-info"
        if erwartet not in vorhanden:
            fehler(f"{zeile} fehlt nach der Installation.")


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
    """Zeit des letzten Commits (dann entsteht aus demselben Stand dasselbe ZIP), sonst jetzt."""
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
    zip_pfad = ziel / f"pauschpilot-{version}-windows.zip"
    python_archiv = laden("python", cache)
    voll_archiv = laden("voll", cache)
    with tempfile.TemporaryDirectory() as tmp:
        bau = Path(tmp) / ordner
        bau.mkdir()
        print("Packe Python aus ...", flush=True)
        python_auspacken(python_archiv, bau / "python")
        lizenzen_holen(voll_archiv, bau / "Lizenzen")
        print("Lade die Pakete aus requirements.txt (Windows) ...", flush=True)
        pakete_installieren(quelle, bau / "python" / "Lib" / "site-packages")

        inhalt = {}  # Name im ZIP -> Bytes (für Textdateien angepasst) oder Pfad
        for rel in dateien(quelle, APP):
            inhalt[f"app/{rel.as_posix()}"] = quelle / rel
        for f in sorted(bau.rglob("*")):
            if f.is_file():
                inhalt[f.relative_to(bau).as_posix()] = f
        for name in ("PauschPilot starten.bat", "PauschPilot Passwort zuruecksetzen.bat"):
            inhalt[name] = windows_text((quelle / "windows" / name).read_bytes())
        liesmich = (quelle / "windows" / "LIESMICH.txt").read_text(encoding="utf-8")
        for platzhalter, wert in {"{VERSION}": version, "{WEBSITE}": werte["KONTAKT"]["website"],
                                  "{EMAIL}": werte["KONTAKT"]["email"], "{JAHR}": werte["URHEBER"]["jahr"],
                                  "{URHEBER}": werte["URHEBER"]["name"]}.items():
            liesmich = liesmich.replace(platzhalter, wert)
        if "{" in liesmich:
            fehler("In LIESMICH.txt ist ein Platzhalter übrig geblieben.")
        inhalt["LIESMICH.txt"] = windows_text(liesmich.encode("utf-8"), bom=True)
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
        stempel = time.gmtime(max(zeitstempel(quelle), 315532800))[:6]  # ZIP kennt keine Zeiten vor 1980
        teil = zip_pfad.with_suffix(".zip.teil")
        with zipfile.ZipFile(teil, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name in sorted(inhalt):
                info = zipfile.ZipInfo(f"{ordner}/{name}", date_time=stempel)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                wert = inhalt[name]
                z.writestr(info, wert if isinstance(wert, bytes) else Path(wert).read_bytes())
        os.replace(teil, zip_pfad)

    h = hashlib.sha256(zip_pfad.read_bytes()).hexdigest()
    groesse = zip_pfad.stat().st_size
    print(f"\nFertig: {zip_pfad}\n  {len(inhalt)} Dateien, {groesse / 1024 / 1024:.1f} MB, Python {PYTHON}\n"
          f"  SHA-256: {h}")
    return zip_pfad


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(description="Windows-Paket von PauschPilot bauen")
    parser.add_argument("--quelle", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="Ordner mit dem PauschPilot-Stand (Standard: dieses Repo)")
    parser.add_argument("--ziel", type=Path, default=Path.cwd(), help="Ordner für das ZIP (Standard: aktueller Ordner)")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "pauschpilot-windows-cache",
                        help="Ordner für die geladenen Python-Archive")
    args = parser.parse_args(argumente)
    bauen(args.quelle.resolve(), args.ziel.resolve(), args.cache.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
