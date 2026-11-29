"""Betrieb mit Docker (Review D1 und Hinweise zu Betrieb und Sicherheit).

- /health antwortet nur „ok“, wenn auch die Datenbank antwortet.
- Das Ladeskript in der docker-compose.yml nimmt Zweige und Versionsmarken (z. B. v1.20.0), schreibt den
  Zugangstoken nie in die Adresse, löscht keine fremden Dateien und startet ohne Internet mit dem alten Stand.
- start.sh leert nur eine eigene Python-Umgebung.
"""
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

import rk.views
from test_app import admin_einrichten

WURZEL = Path(__file__).resolve().parents[1]
COMPOSE = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")


def ladeskript() -> str:
    """Das Shell-Skript des Dienstes „code“ aus der docker-compose.yml (ohne YAML-Paket gelesen)."""
    zeilen = COMPOSE.splitlines()
    start = zeilen.index("  code:")
    befehl = next(i for i in range(start, len(zeilen)) if zeilen[i] == "    command:")
    assert zeilen[befehl + 1] == "      - |"
    skript = []
    for z in zeilen[befehl + 2:]:
        if z.strip() and not z.startswith(" " * 8):
            break
        skript.append(z[8:])
    return "\n".join(skript).replace("$$", "$") + "\n"


# ---------------------------------------------------------------- /health

def test_health_ok(app):
    r = app.test_client().get("/health")
    assert r.status_code == 200 and r.get_data(as_text=True) == "ok"


def test_health_ohne_datenbank_503(app, monkeypatch):
    admin_einrichten(app)

    def kaputt():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(rk.views, "verbindung", kaputt)
    r = app.test_client().get("/health")
    assert r.status_code == 503 and "Datenbank" in r.get_data(as_text=True)


# ---------------------------------------------------------------- docker-compose.yml

def test_compose_ohne_zugangsdaten_in_der_adresse():
    assert "GIT_ASKPASS" in COMPOSE
    assert "$$GIT_TOKEN@" not in COMPOSE and "://$$GIT_BENUTZER" not in COMPOSE
    assert 'GIT_TOKEN: ""' in COMPOSE   # im Repo nie ein Schlüssel


def test_compose_mit_versionsmarken_und_schutzeinstellungen():
    assert "git ls-remote --heads --tags" in COMPOSE
    assert 'ZEITLIMIT="timeout 30"' in COMPOSE and "GIT_HTTP_LOW_SPEED_TIME" in COMPOSE   # hängt nicht endlos
    assert COMPOSE.count("no-new-privileges:true") == 2
    assert COMPOSE.count("cap_drop:") == 2


def test_start_sh_leert_keine_fremden_ordner():
    text = (WURZEL / "start.sh").read_text(encoding="utf-8")
    pruefung, loeschen = text.index('[ ! -f "$VENV/pyvenv.cfg" ]'), text.index('find "$VENV" -mindepth 1')
    assert pruefung < loeschen


# ---------------------------------------------------------------- Ladeskript wirklich ausführen

braucht_sh_und_git = pytest.mark.skipif(not (shutil.which("sh") and shutil.which("git")) or os.name == "nt",
                                        reason="braucht sh und git (Linux)")


@pytest.fixture()
def lader(tmp_path):
    """Kleines Git-Repo mit zwei Versionen (Marke v1.0.0) und das Ladeskript mit Pfaden im Testordner."""
    def git(*args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)
    quelle = tmp_path / "quelle"
    git("init", "-q", "-b", "main", str(quelle))
    for k, v in (("user.email", "test@example.org"), ("user.name", "Test")):
        git("config", k, v, cwd=quelle)
    (quelle / "datei").write_text("eins")
    git("add", ".", cwd=quelle)
    git("commit", "-qm", "Version 1", cwd=quelle)
    git("tag", "v1.0.0", cwd=quelle)
    (quelle / "datei").write_text("zwei")
    git("commit", "-qam", "Version 2", cwd=quelle)
    git("clone", "-q", "--bare", str(quelle), str(tmp_path / "repo.git"))
    code = tmp_path / "code"
    code.mkdir()
    skript = tmp_path / "lade.sh"
    skript.write_text(ladeskript().replace("/code", str(code)).replace("/tmp/askpass", str(tmp_path / "askpass")))

    def laden(zweig, repo=f"file://{tmp_path}/repo.git", token=""):
        umgebung = dict(os.environ, GIT_REPO=repo, GIT_BRANCH=zweig, GIT_BENUTZER="", GIT_TOKEN=token)
        r = subprocess.run(["sh", str(skript)], env=umgebung, capture_output=True, text=True)
        inhalt = (code / "datei").read_text() if (code / "datei").exists() else None
        return r.returncode, r.stdout + r.stderr, inhalt
    laden.code = code
    return laden


@braucht_sh_und_git
def test_zweig_und_versionsmarke(lader):
    assert lader("main")[0::2] == (0, "zwei")
    assert lader("v1.0.0")[0::2] == (0, "eins")       # festgelegt auf eine Version
    assert lader("main")[0::2] == (0, "zwei")         # und wieder zurück
    status, ausgabe, inhalt = lader("v9.9.9")
    assert status == 1 and "weder einen Zweig noch eine Versionsmarke v9.9.9" in ausgabe and inhalt == "zwei"


@braucht_sh_und_git
def test_neu_mit_versionsmarke(lader):
    status, ausgabe, inhalt = lader("v1.0.0")
    assert (status, inhalt) == (0, "eins") and "advice" not in ausgabe


@braucht_sh_und_git
def test_fremde_dateien_werden_nicht_geloescht(lader):
    (lader.code / "wichtig.txt").write_text("nicht löschen")
    status, ausgabe, _ = lader("main")
    assert status == 1 and "liegen fremde Dateien" in ausgabe
    assert (lader.code / "wichtig.txt").read_text() == "nicht löschen"


@braucht_sh_und_git
def test_ohne_internet_mit_altem_stand(lader, tmp_path):
    assert lader("main")[0] == 0
    status, ausgabe, inhalt = lader("main", repo=f"file://{tmp_path}/gibt-es-nicht.git")
    assert (status, inhalt) == (0, "zwei") and "startet mit dem bisher geladenen Stand" in ausgabe


@braucht_sh_und_git
def test_token_nicht_in_der_adresse(lader, tmp_path):
    status, _, _ = lader("main", token="geheim&#$")
    assert status == 0
    konfig = (lader.code / ".git" / "config").read_text()
    assert "geheim" not in konfig and not (tmp_path / "askpass").exists()
