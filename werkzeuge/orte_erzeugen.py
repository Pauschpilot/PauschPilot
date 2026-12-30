"""Ortsverzeichnis für PauschPilot erzeugen: rk/daten/orte.csv.gz

Quelle sind die Städtelisten von GeoNames (https://www.geonames.org/, Lizenz CC BY 4.0), und zwar die Liste
„cities5000“ (alle Orte ab 5.000 Einwohnern). Gelesen werden zwei Formen:

* die Originaldatei von GeoNames, cities5000.txt (aus cities5000.zip, durch Tabulatoren getrennt), oder
* cities5000.json aus dem Python-Paket geonamescache (enthält dieselben Daten von GeoNames).

Aufruf:  python werkzeuge/orte_erzeugen.py <cities5000.txt oder .json> [Zieldatei]

Das Ergebnis enthält je Suchname und Land nur den größten Ort mit Einwohnerzahl (in Tausend) und Region. Gesucht wird in PauschPilot nach vereinfachten
Namen (siehe rk/orte.py, Funktion `vereinfachen`); deutsche und andere Schreibweisen (Mailand, Pressburg) kommen aus
den alternativen Namen von GeoNames. Die Datei ist gzip-gepackt und ohne Zeitstempel, damit sie bei gleichen Daten
genau gleich bleibt.
"""
import csv
import gzip
import json
import sys
from datetime import date
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
from rk.orte import vereinfachen  # noqa: E402  (dieselbe Vereinfachung wie bei der Suche)

ZIEL = WURZEL / "rk" / "daten" / "orte.csv.gz"


def lateinisch(name: str) -> bool:
    """Nur Namen in lateinischer Schrift – andere Schriften tippt in PauschPilot niemand."""
    return all(ord(z) < 0x250 or 0x1E00 <= ord(z) <= 0x1EFF for z in name)


def brauchbar(name: str) -> bool:
    if not name or not lateinisch(name) or any(z.isdigit() for z in name):
        return False
    return not (name.isupper() and len(name) <= 4)  # Kürzel wie Flughafen-Codes


def orte_lesen(datei: Path):
    """Liefert je Ort (geonameid, name, alternative Namen, Ländercode, Einwohner, Region)."""
    if datei.suffix.lower() == ".json":
        for o in json.loads(datei.read_text(encoding="utf-8")).values():
            yield (int(o["geonameid"]), o["name"], o.get("alternatenames") or [], o["countrycode"],
                   int(o.get("population") or 0), o.get("admin1code") or "")
        return
    with datei.open(encoding="utf-8", newline="") as f:
        for z in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(z) < 15:
                continue
            yield int(z[0]), z[1], [a for a in z[3].split(",") if a], z[8], int(z[14] or 0), z[10]


def erzeugen(quelle: Path, ziel: Path = ZIEL) -> dict:
    tabelle: dict[str, dict[str, tuple]] = {}
    anzahl = 0
    for gid, name, andere, land, einwohner, region in orte_lesen(quelle):
        if not land:
            continue
        anzahl += 1
        namen = {name} | {a for a in andere if len(a) >= 3 and brauchbar(a)}
        for n in namen:
            schluessel = vereinfachen(n)
            if not schluessel:
                continue
            bisher = tabelle.setdefault(schluessel, {}).get(land)
            if bisher is None or (einwohner, -gid) > (bisher[0], -bisher[1]):
                tabelle[schluessel][land] = (einwohner, gid, region)
    zeilen = [
        "# PauschPilot-Ortsverzeichnis: Auszug aus GeoNames (https://www.geonames.org/), "
        "Lizenz CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
        "# Geändert: nur Orte ab 5.000 Einwohnern und lateinische Schreibweisen, Namen vereinfacht "
        "(klein, ohne Akzente), je Name und Land nur der größte Ort",
        f"# Erzeugt mit werkzeuge/orte_erzeugen.py am {date.today().isoformat()} aus {quelle.name}",
        "# suchname;land:einwohner-in-tausend:region|… (Region = admin1 bei GeoNames)",
    ]
    for schluessel in sorted(tabelle):
        eintraege = sorted(tabelle[schluessel].items(), key=lambda kv: (-kv[1][0], kv[0]))
        zeilen.append(schluessel + ";" + "|".join(
            f"{land}:{max(1, round(e / 1000))}:{region}" for land, (e, _gid, region) in eintraege))
    daten = ("\n".join(zeilen) + "\n").encode("utf-8")
    ziel.write_bytes(gzip.compress(daten, compresslevel=9, mtime=0))
    return {"orte": anzahl, "suchnamen": len(tabelle), "bytes": ziel.stat().st_size}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ergebnis = erzeugen(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else ZIEL)
    print(f"{ergebnis['orte']} Orte, {ergebnis['suchnamen']} Suchnamen, {ergebnis['bytes'] / 1e6:.1f} MB")
