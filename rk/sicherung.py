"""Sicherung als ZIP herunterladen und wieder einspielen.

Eine Sicherung kann von außen kommen, etwa als angeblich „reparierte“ Datei per Mail. Deshalb prüft PauschPilot
sie vollständig, bevor sich am laufenden Stand etwas ändert:
- Größe der Datei und der ausgepackten Einträge ist begrenzt; ausgepackt wird Stück für Stück (keine ZIP-Bombe).
- Die Datenbank muss unversehrt sein und darf nur Tabellen und Indizes enthalten. Trigger, Ansichten und
  berechnete Spalten legt PauschPilot nie an – eine Sicherung damit wird abgelehnt. Fremde Tabellen fallen weg.
- Dateinamen der Abrechnungen und Bewirtungsbelege dürfen keine Ordnerangaben enthalten.
- Es muss mindestens ein aktives Unternehmer-Konto geben.
Alles wird in einem Arbeitsordner im Datenordner vorbereitet und erst danach ausgetauscht. Während des Austauschs
nimmt PauschPilot keine anderen Anfragen an; geht dabei etwas schief, kommt der alte Stand zurück. Danach bekommt
die Installation einen neuen geheimen Schlüssel – alle sind abgemeldet, alte Anmelde-Cookies gelten nicht mehr."""
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import zipfile
import zlib
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from flask import current_app, g, jsonify, request, session

from . import marke, sitzung
from .db import (ABRECHNUNGSDATEI, BEWIRTUNGSDATEI, aktualisieren, datenordner, db_pfad, neuer_geheimschluessel,
                 protokolliere,
                 schliessen, verbindung)

MB = 1024 * 1024
MAX_UPLOAD = 1024 * MB          # größte Sicherung, die sich einspielen lässt (sonst gilt MAX_CONTENT_LENGTH)
MAX_ENTPACKT = 4 * 1024 * MB    # alle Einträge zusammen, ausgepackt
MAX_EINTRAEGE = 100_000
RESERVE = 50 * MB               # so viel soll im Datenordner nach dem Einspielen noch frei sein
WARTEN_SEKUNDEN = 20            # so lange wartet die Wiederherstellung, bis andere Anfragen fertig sind
ARBEITSORDNER = ".wiederherstellung-"
DB_NAME = "reisekosten.sqlite"
LOGO_NAME = re.compile(r"(kopf|pdf)\.(svg|png|jpe?g)", re.IGNORECASE)
DATEIORDNER = ("abrechnungen", "bewirtungen", "logo")  # Unterordner mit Dateien, die in die Sicherung gehören
WARTUNG_TEXT = "PauschPilot spielt gerade eine Sicherung ein. Bitte lade die Seite in einer Minute neu."


class Abgelehnt(Exception):
    """Die Sicherung wird nicht eingespielt. Am bisherigen Stand hat sich nichts geändert."""


class Fehlgeschlagen(Exception):
    """Beim Austausch ging etwas schief, und der bisherige Stand ließ sich nicht vollständig zurückholen."""


def groesse_text(anzahl: int) -> str:
    if anzahl < MB:
        return "unter 1 MB"
    if anzahl < 1024 * MB:
        return f"{round(anzahl / MB)} MB"
    return f"{anzahl / (1024 * MB):.1f}".rstrip("0").rstrip(".").replace(".", ",") + " GB"


# ---------------------------------------------------------------- Betrieb: laufende Anfragen und Wartung
class Betrieb:
    """Zählt laufende Anfragen. Während einer Wiederherstellung bekommen neue Anfragen eine Wartungsseite,
    und der Austausch beginnt erst, wenn alle anderen Anfragen fertig sind."""

    def __init__(self):
        self._bedingung = threading.Condition()
        self.aktiv = 0
        self.wartung = False

    def beginn(self) -> bool:
        with self._bedingung:
            if self.wartung:
                return False
            self.aktiv += 1
            return True

    def ende(self) -> None:
        with self._bedingung:
            self.aktiv -= 1
            self._bedingung.notify_all()

    @contextmanager
    def allein(self, eigene: int = 1, sekunden: float | None = None):
        with self._bedingung:
            if self.wartung:
                raise Abgelehnt("Gerade läuft schon eine andere Wiederherstellung.")
            self.wartung = True
            warten = WARTEN_SEKUNDEN if sekunden is None else sekunden
            if not self._bedingung.wait_for(lambda: self.aktiv <= eigene, timeout=warten):
                self.wartung = False
                raise Abgelehnt("PauschPilot ist gerade noch mit anderen Anfragen beschäftigt. "
                                "Bitte versuche es in einer Minute noch einmal.")
        try:
            yield
        finally:
            with self._bedingung:
                self.wartung = False


def betrieb() -> Betrieb:
    return current_app.extensions["pauschpilot_betrieb"]


def _wartung_antwort():
    # Bewusst ohne Vorlage: die Kopfzeile liest aus der Datenbank, die gerade ausgetauscht wird
    if request.path.startswith("/api/"):
        antwort = jsonify({"ok": False, "fehler": [WARTUNG_TEXT]})
    else:
        antwort = current_app.make_response(
            '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>Einen Moment bitte</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
            '<body style="font-family: sans-serif; max-width: 34rem; margin: 4rem auto; padding: 0 1rem; color: #0B2146">'
            f'<h1>Einen Moment bitte</h1><p>{WARTUNG_TEXT}</p></body></html>')
    antwort.status_code = 503
    antwort.headers["Retry-After"] = "60"
    return antwort


def _unternehmer_angemeldet() -> bool:
    """Gehört die Anfrage zu einem angemeldeten, aktiven Unternehmer? Nur dann gilt beim Einspielen die hohe Grenze
    für Sicherungen – sonst könnte jeder ohne Anmeldung bis zu 1 GB hochladen, das PauschPilot erst annimmt und
    durchliest, bevor es die Anfrage ablehnt."""
    uid = session.get("uid")
    if uid is None:
        return False
    try:
        z = verbindung().execute("SELECT rolle, aktiv, passwort_version FROM nutzer WHERE id = ?", (uid,)).fetchone()
        return (z is not None and bool(z["aktiv"]) and z["rolle"] == "unternehmer"
                and session.get("pw_v") == z["passwort_version"] and sitzung.gueltig(uid))
    except sqlite3.Error:
        return False


def einrichten(app) -> None:
    app.extensions["pauschpilot_betrieb"] = Betrieb()

    @app.before_request
    def _anfrage_beginnt():
        if request.endpoint == "rk.health":
            return None
        if not betrieb().beginn():
            return _wartung_antwort()
        g.pp_gezaehlt = True
        if request.endpoint == "rk.sicherung_wiederherstellen" and _unternehmer_angemeldet():
            request.max_content_length = MAX_UPLOAD  # eigene, höhere Grenze – nur hier und nur für Unternehmer
        return None

    @app.teardown_request
    def _anfrage_endet(_fehler=None):
        if g.pop("pp_gezaehlt", False):
            betrieb().ende()


def aufraeumen(app) -> None:
    """Beim Start: Reste einer abgebrochenen Wiederherstellung (z. B. Stromausfall mittendrin) beseitigen."""
    ordner = Path(app.config["DATEN"])
    if not ordner.is_dir():
        return
    for arbeit in sorted(ordner.glob(ARBEITSORDNER + "*")):
        if not arbeit.is_dir():
            continue
        alt = arbeit / "alt"
        if not (ordner / DB_NAME).exists() and (alt / DB_NAME).exists():
            os.replace(alt / DB_NAME, ordner / DB_NAME)
            app.logger.warning("Eine Wiederherstellung wurde unterbrochen. Die bisherige Datenbank ist zurückgeholt.")
        if alt.is_dir() and any(p.is_file() for p in alt.rglob("*")):
            app.logger.warning(
                "Eine Wiederherstellung wurde unterbrochen. Beiseitegelegte Dateien liegen in %s im Datenordner; der "
                "Stand davor liegt außerdem als vor_wiederherstellung_*.zip bereit.", arbeit.name)
            continue
        shutil.rmtree(arbeit, ignore_errors=True)


# ---------------------------------------------------------------- Sicherung herunterladen
def groesse() -> int:
    """Ungefähre Größe einer Sicherung in Byte (ungepackt, also eher etwas zu hoch)."""
    ordner = datenordner()
    summe = 0
    for datei in [db_pfad(), Path(str(db_pfad()) + "-wal")] + [
            f for unterordner in DATEIORDNER for f in (ordner / unterordner).glob("*")]:
        if datei.is_file():
            summe += datei.stat().st_size
    return summe


def schreiben(datei) -> None:
    """Schreibt die Sicherung (Datenbank, Abrechnungen, Bewirtungsbelege, Logos) als ZIP in eine geöffnete Datei."""
    ordner = datenordner()
    with tempfile.TemporaryDirectory() as tmp:
        kopie = Path(tmp) / DB_NAME
        ziel = sqlite3.connect(kopie)
        verbindung().backup(ziel)
        ziel.close()
        with zipfile.ZipFile(datei, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(kopie, DB_NAME)
            for unterordner in DATEIORDNER:
                for f in sorted((ordner / unterordner).glob("*")):
                    if f.is_file():
                        z.write(f, f"{unterordner}/{f.name}")


# ---------------------------------------------------------------- Sicherung einspielen
def _ziel(name: str) -> Path | None:
    """Wohin ein Eintrag der ZIP-Datei gehört – None für alles, was nicht in eine Sicherung gehört."""
    if name == DB_NAME:
        return Path(DB_NAME)
    teile = name.split("/")
    if len(teile) != 2:
        return None
    ordner, datei = teile
    if ordner == "abrechnungen" and ABRECHNUNGSDATEI.fullmatch(datei):
        return Path(ordner, datei)
    if ordner == "bewirtungen" and BEWIRTUNGSDATEI.fullmatch(datei):
        return Path(ordner, datei)
    if ordner == "logo" and LOGO_NAME.fullmatch(datei):
        art, endung = datei.rsplit(".", 1)
        if f".{endung.lower()}" in marke.ERLAUBT[art.lower()]:
            return Path(ordner, datei)
    return None


def _auspacken(quelle, neu: Path) -> dict:
    try:
        archiv = zipfile.ZipFile(quelle)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise Abgelehnt("Die Datei ist keine gültige ZIP-Datei.") from None
    with archiv:
        eintraege = archiv.infolist()
        if len(eintraege) > MAX_EINTRAEGE:
            raise Abgelehnt("Die ZIP-Datei enthält ungewöhnlich viele Einträge.")
        plan, uebersprungen = {}, 0
        for info in eintraege:
            if info.is_dir():
                continue
            rel = _ziel(info.filename)
            if rel is None:
                uebersprungen += 1
            else:
                plan[rel] = info
        if Path(DB_NAME) not in plan:
            raise Abgelehnt(f"In der Datei fehlt {DB_NAME}. Ist das eine Sicherung aus PauschPilot?")
        gesamt = sum(info.file_size for info in plan.values())
        if gesamt > MAX_ENTPACKT:
            raise Abgelehnt(f"Die Sicherung ist ausgepackt größer als {groesse_text(MAX_ENTPACKT)}.")
        noetig = gesamt + groesse() + RESERVE  # ausgepackt + Kopie des bisherigen Stands
        frei = shutil.disk_usage(neu.parent).free
        if frei < noetig:
            raise Abgelehnt(f"Im Datenordner ist zu wenig Platz frei (nötig etwa {groesse_text(noetig)}, "
                            f"frei {groesse_text(frei)}).")
        rest = MAX_ENTPACKT
        try:
            for rel, info in plan.items():
                ziel = neu / rel
                ziel.parent.mkdir(parents=True, exist_ok=True)
                with archiv.open(info) as lesen, open(ziel, "wb") as schreiben_:
                    while block := lesen.read(MB):
                        rest -= len(block)
                        if rest < 0:
                            raise Abgelehnt(f"Die Sicherung ist ausgepackt größer als {groesse_text(MAX_ENTPACKT)}.")
                        schreiben_.write(block)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError) as err:
            current_app.logger.warning("Sicherung nicht lesbar: %s", err)
            raise Abgelehnt("Die ZIP-Datei ist beschädigt, unvollständig oder verschlüsselt.") from None
    return {"dateien": len(plan) - 1, "uebersprungen": uebersprungen}


def _bezeichner(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _referenz() -> tuple[dict, set]:
    """Tabellen, Spalten und Indizes, die PauschPilot selbst anlegt."""
    con = sqlite3.connect(":memory:")
    try:
        aktualisieren(con, mit_pauschalen=False)  # nur der Aufbau – die Pauschalentabellen braucht der Vergleich nicht
        tabellen = [z[0] for z in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        spalten = {t: {z[1] for z in con.execute(f"PRAGMA table_info({_bezeichner(t)})")} for t in tabellen}
        indizes = {z[0] for z in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    finally:
        con.close()
    return spalten, indizes


def _unversehrt(con) -> bool:
    return [z[0] for z in con.execute("PRAGMA integrity_check")] == ["ok"]


def _datenbank_pruefen(pfad: Path, spalten: dict, indizes: set) -> list:
    """Prüft die Datenbank nur lesend. Liefert fremde Tabellen und Indizes, die beim Vorbereiten wegfallen."""
    fremd = []
    con = sqlite3.connect("file:" + quote(str(pfad)) + "?mode=ro&immutable=1", uri=True)
    try:
        con.execute("PRAGMA trusted_schema = OFF")
        if not _unversehrt(con):
            raise Abgelehnt("Die Datenbank in der Sicherung ist beschädigt.")
        for typ, name, sql in con.execute("SELECT type, name, sql FROM sqlite_master").fetchall():
            if typ not in ("table", "index") or (sql or "").lstrip().upper().startswith("CREATE VIRTUAL"):
                raise Abgelehnt("Die Sicherung enthält Bestandteile, die PauschPilot nie anlegt (z. B. Trigger). "
                                "Aus Sicherheitsgründen wird sie nicht eingespielt.")
            if typ == "table":
                if any(z[6] for z in con.execute(f"PRAGMA table_xinfo({_bezeichner(name)})")):
                    raise Abgelehnt("Die Sicherung enthält berechnete Felder, die PauschPilot nie anlegt. "
                                    "Aus Sicherheitsgründen wird sie nicht eingespielt.")
                if name not in spalten and name != "sqlite_sequence" and not name.startswith("sqlite_stat"):
                    fremd.append(("TABLE", name))
            elif name not in indizes and not name.startswith("sqlite_autoindex_"):
                fremd.append(("INDEX", name))
    finally:
        con.close()
    return fremd


def _datenbank_vorbereiten(pfad: Path) -> dict:
    """Prüft die Datenbank im Arbeitsordner, bringt sie auf den aktuellen Stand und prüft sie danach noch einmal."""
    try:
        spalten, indizes = _referenz()
        fremd = _datenbank_pruefen(pfad, spalten, indizes)
        con = sqlite3.connect(pfad)
        try:
            con.execute("PRAGMA trusted_schema = OFF")
            con.execute("PRAGMA journal_mode = DELETE")
            for typ, name in fremd:
                con.execute(f"DROP {typ} IF EXISTS {_bezeichner(name)}")
            aktualisieren(con)  # ältere Sicherungen auf den aktuellen Stand bringen
            con.execute("DELETE FROM sitzungen")  # Anmeldungen aus der Zeit der Sicherung gelten nicht mehr
            for tabelle, soll in spalten.items():
                ist = {z[1] for z in con.execute(f"PRAGMA table_info({_bezeichner(tabelle)})")}
                if soll - ist:
                    raise Abgelehnt("Die Datenbank in der Sicherung ist unvollständig: Es fehlen Felder.")
            for spalte in ("pdf", "csv", "pdf_storno", "csv_storno"):
                for (wert,) in con.execute(f"SELECT {spalte} FROM abrechnungen WHERE {spalte} IS NOT NULL"):
                    if not ABRECHNUNGSDATEI.fullmatch(str(wert)):
                        raise Abgelehnt("Die Sicherung enthält ungültige Dateinamen bei den Abrechnungen.")
            for tabelle, spalten_ in (("bewirtungen", ("pdf", "pdf_storno")),
                                      ("bewirtung_dateien", ("original", "ansicht", "aufbereitet"))):
                for spalte in spalten_:
                    for (wert,) in con.execute(f"SELECT {spalte} FROM {tabelle} WHERE {spalte} IS NOT NULL"):
                        if not BEWIRTUNGSDATEI.fullmatch(str(wert)):
                            raise Abgelehnt("Die Sicherung enthält ungültige Dateinamen bei den Bewirtungsbelegen.")
            unternehmer = [z[0] for z in con.execute(
                "SELECT benutzername FROM nutzer WHERE rolle = 'unternehmer' AND aktiv = 1 ORDER BY benutzername")]
            if not unternehmer:
                raise Abgelehnt("In der Sicherung gibt es kein aktives Unternehmer-Konto; danach könnte niemand mehr "
                                "alles verwalten.")
            if not _unversehrt(con):
                raise Abgelehnt("Die Datenbank in der Sicherung ist beschädigt.")
            bericht = {"unternehmer": unternehmer,
                       "reisen": con.execute("SELECT COUNT(*) FROM reisen").fetchone()[0],
                       "abrechnungen": con.execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0],
                       "bewirtungen": con.execute("SELECT COUNT(*) FROM bewirtungen").fetchone()[0],
                       "entfernt": [name for _, name in fremd]}
            con.commit()
        finally:
            con.close()
    except sqlite3.Error as err:
        current_app.logger.warning("Datenbank der Sicherung unbrauchbar: %s", err)
        raise Abgelehnt("Die Datenbank in der Sicherung ist beschädigt oder passt nicht zu PauschPilot.") from None
    return bericht


def _tauschen(ordner: Path, neu: Path, alt: Path) -> None:
    """Tauscht Datenbank und Dateien gegen die vorbereiteten aus. Bisherige Dateien kommen nach `alt`;
    geht unterwegs etwas schief, wird alles zurückgetauscht."""
    erledigt = []  # (Ziel, beiseitegelegt unter) – None: Datei war neu

    def beiseite(ziel: Path, rel: Path) -> None:
        ablage = alt / rel
        ablage.parent.mkdir(parents=True, exist_ok=True)
        os.replace(ziel, ablage)
        erledigt.append((ziel, ablage))

    try:
        for rest in ("-wal", "-shm", "-journal"):  # nach dem Schließen aller Verbindungen meist gar nicht vorhanden
            datei = ordner / (DB_NAME + rest)
            if datei.exists():
                beiseite(datei, Path(datei.name))
        neue = sorted(p.relative_to(neu) for p in neu.rglob("*") if p.is_file())
        # Ein Logo aus der Sicherung ersetzt das bisherige derselben Art, auch mit anderer Endung
        for art in {rel.name.split(".")[0].lower() for rel in neue if rel.parts[0] == "logo"}:
            for datei in (ordner / "logo").glob("*"):
                if datei.is_file() and datei.name.split(".")[0].lower() == art:
                    beiseite(datei, Path("logo", datei.name))
        for rel in neue:
            ziel = ordner / rel
            ziel.parent.mkdir(parents=True, exist_ok=True)
            if ziel.exists():
                beiseite(ziel, rel)
            os.replace(neu / rel, ziel)
            erledigt.append((ziel, None))
    except OSError:
        current_app.logger.exception("Austausch bei der Wiederherstellung fehlgeschlagen, bisheriger Stand kommt zurück")
        vollstaendig = True
        for ziel, ablage in reversed(erledigt):
            try:
                if ablage is None:
                    ziel.unlink(missing_ok=True)
                else:
                    os.replace(ablage, ziel)
            except OSError:
                vollstaendig = False
                current_app.logger.exception("Zurückholen von %s fehlgeschlagen", ziel)
        if not vollstaendig:
            raise Fehlgeschlagen from None
        raise Abgelehnt("Beim Austausch der Dateien ist ein Fehler aufgetreten; der bisherige Stand wurde "
                        "zurückgeholt.") from None


def _neuer_name(ordner: Path, stamm: str) -> Path:
    """Freier Dateiname – zwei Wiederherstellungen in derselben Sekunde überschreiben sich nicht."""
    kandidat, nummer = ordner / f"{stamm}.zip", 2
    while kandidat.exists():
        kandidat, nummer = ordner / f"{stamm}_{nummer}.zip", nummer + 1
    return kandidat


def wiederherstellen(quelle, dateiname: str) -> dict:
    """Spielt eine Sicherung ein (`quelle`: geöffnete ZIP-Datei). Liefert einen Bericht für die Meldung.

    Abgelehnt: nichts geändert. Fehlgeschlagen: Austausch abgebrochen, Rückweg unvollständig."""
    ordner = datenordner()
    arbeit = Path(tempfile.mkdtemp(prefix=ARBEITSORDNER, dir=ordner))
    try:
        neu = arbeit / "neu"
        neu.mkdir()
        bericht = _auspacken(quelle, neu)
        bericht.update(_datenbank_vorbereiten(neu / DB_NAME))
        with betrieb().allein(eigene=1 if g.get("pp_gezaehlt") else 0):
            schliessen()
            kopie = _neuer_name(ordner, f"vor_wiederherstellung_{datetime.now():%Y%m%d_%H%M%S}")
            try:
                with open(kopie, "wb") as f:
                    schreiben(f)
            except OSError:
                kopie.unlink(missing_ok=True)
                current_app.logger.exception("Kopie des bisherigen Stands fehlgeschlagen")
                raise Abgelehnt("Der bisherige Stand ließ sich nicht sichern (Datenordner voll?).") from None
            finally:
                schliessen()
            bericht["kopie"] = kopie.name
            _tauschen(ordner, neu, arbeit / "alt")
            # Ab hier gilt der neue Stand
            try:
                protokolliere("Sicherung wiederhergestellt", dateiname[:200],
                              {"kopie_vorher": kopie.name, "aktive_unternehmer": bericht["unternehmer"],
                               "reisen": bericht["reisen"], "abrechnungen": bericht["abrechnungen"],
                               "bewirtungen": bericht["bewirtungen"],
                               "entfernt": bericht["entfernt"], "uebersprungen": bericht["uebersprungen"]})
                verbindung().commit()
            except sqlite3.DatabaseError:
                current_app.logger.exception("Protokolleintrag zur Wiederherstellung fehlgeschlagen")
            finally:
                schliessen()
            try:
                current_app.secret_key = neuer_geheimschluessel(ordner)
            except OSError:
                current_app.secret_key = os.urandom(32)  # gilt bis zum nächsten Neustart
                current_app.logger.exception("Neuer geheimer Schlüssel konnte nicht gespeichert werden")
    finally:
        shutil.rmtree(arbeit, ignore_errors=True)
    return bericht
