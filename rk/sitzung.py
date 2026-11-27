"""Anmeldungen auf dem Server: Jede Anmeldung bekommt ein zufälliges Kennzeichen, das im Anmelde-Cookie steht.
In der Datenbank liegt nur dessen Prüfsumme. Abmelden löscht den Eintrag – eine vorher kopierte Kopie des Cookies
gilt danach nicht mehr. Passwortwechsel, Deaktivieren und „auf allen anderen Geräten abmelden“ löschen die übrigen
Einträge der Person. Nach 30 Tagen ohne Nutzung läuft eine Anmeldung ab."""
import hashlib
import secrets
from datetime import datetime, timedelta

from flask import session

from .db import jetzt, verbindung

LEBENSDAUER = timedelta(days=30)   # ohne Nutzung; jede Nutzung verlängert
AUFFRISCHEN = timedelta(minutes=10)  # „zuletzt“ höchstens so oft schreiben
HOECHSTENS = 20                     # Anmeldungen je Person; die ältesten fallen weg


def _kennung(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _zeit(delta: timedelta) -> str:
    return (datetime.now() - delta).strftime("%Y-%m-%dT%H:%M:%S")


def anlegen(uid: int) -> str:
    """Neue Anmeldung; liefert das Kennzeichen für das Cookie. Speichern (commit) macht der Aufrufer."""
    con = verbindung()
    con.execute("DELETE FROM sitzungen WHERE zuletzt < ?", (_zeit(LEBENSDAUER),))
    token = secrets.token_urlsafe(32)
    con.execute("INSERT INTO sitzungen (kennung, nutzer_id, erstellt, zuletzt) VALUES (?, ?, ?, ?)",
                (_kennung(token), uid, jetzt(), jetzt()))
    con.execute("DELETE FROM sitzungen WHERE nutzer_id = ? AND kennung NOT IN (SELECT kennung FROM sitzungen "
                "WHERE nutzer_id = ? ORDER BY zuletzt DESC, erstellt DESC LIMIT ?)", (uid, uid, HOECHSTENS))
    return token


def gueltig(uid: int) -> bool:
    """Gehört das Kennzeichen im Cookie zu einer laufenden Anmeldung dieser Person?"""
    token = session.get("sid")
    if not isinstance(token, str) or not token:
        return False
    con = verbindung()
    z = con.execute("SELECT zuletzt FROM sitzungen WHERE kennung = ? AND nutzer_id = ?",
                    (_kennung(token), uid)).fetchone()
    if z is None:
        return False
    if z["zuletzt"] < _zeit(LEBENSDAUER):
        con.execute("DELETE FROM sitzungen WHERE kennung = ?", (_kennung(token),))
        con.commit()
        return False
    if z["zuletzt"] < _zeit(AUFFRISCHEN):
        con.execute("UPDATE sitzungen SET zuletzt = ? WHERE kennung = ?", (jetzt(), _kennung(token)))
        con.commit()
    return True


def beenden() -> None:
    """Die eigene, aktuelle Anmeldung beenden (Abmelden)."""
    token = session.get("sid")
    if isinstance(token, str) and token:
        verbindung().execute("DELETE FROM sitzungen WHERE kennung = ?", (_kennung(token),))


def alle_beenden(uid: int, ausser_eigener: bool = False) -> int:
    """Alle Anmeldungen einer Person beenden, auf Wunsch außer der aktuellen. Liefert die Anzahl."""
    token = session.get("sid") if ausser_eigener else None
    con = verbindung()
    if isinstance(token, str) and token:
        cur = con.execute("DELETE FROM sitzungen WHERE nutzer_id = ? AND kennung != ?", (uid, _kennung(token)))
    else:
        cur = con.execute("DELETE FROM sitzungen WHERE nutzer_id = ?", (uid,))
    return cur.rowcount


def andere(uid: int) -> int:
    """Anzahl weiterer laufender Anmeldungen dieser Person (andere Geräte oder Browser)."""
    token = session.get("sid") or ""
    return verbindung().execute(
        "SELECT COUNT(*) FROM sitzungen WHERE nutzer_id = ? AND kennung != ? AND zuletzt >= ?",
        (uid, _kennung(token), _zeit(LEBENSDAUER))).fetchone()[0]
