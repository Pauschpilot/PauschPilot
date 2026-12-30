import csv
import hashlib
import hmac
import io
import re
import json
import os
import tempfile
import time
import zipfile
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, make_response, redirect,
                   render_template, request, send_file, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

from . import (datev, entra, farben, lizenzen, lokal, marke, orte, pdf, sicherung, sitzung, statistik, tipps,
               schutz, unterschrift, zweifaktor)
from . import belegbild, belegtext
from . import bewirtung as bw
from .berechnung import ART_KURZ, ART_TEXT, INLAND, MAHLZEIT_TEXT, ZUZAHLUNG_FELD, ZUZAHLUNG_HOECHSTENS
from .db import (ADMIN, ANMELDUNG, FEHLVERSUCH, OTP_AUS, ROLLEN, STARTPASSWORT_MIN, abrechnungsdatei, bewirtungsdatei,
                 datenordner,
                 einstellungen, jetzt,
                 CSV_SPALTEN, MITGELIEFERT, abweichung_von_mitgeliefert, datum_streng, mitgelieferte_csv,
                 monat_streng, pauschalen_aus_csv, pauschalen_betraege, protokolliere,
                 schreibsperre, speichere_einstellungen, startpasswort_unsicher, uhrzeit_streng, verbindung, zahl)
from .dienste import (STATUS, abrechenbar, abrechnungsart, alle_nutzer, alle_reisen, als_arbeitnehmer, anzeigename,
                      KM_HOECHSTENS, KM_SATZ_HOECHSTENS, buchungen, ist_mitarbeiter, km_satz_cent, konten_fuer,
                      lade_pauschalen, monatsname,
                      naechste_abrechnungsnr,
                      naechste_nr, reisen_im_zeitraum, standardkonten, wj_beginn_monat, zeitraum_text)
from .formate import datum, euro, stunden

bp = Blueprint("rk", __name__)


# ---------------------------------------------------------------- Anmeldung und Rechte
# Jede Person meldet sich mit Benutzername und Passwort an. Selbst registrieren geht nicht:
# Benutzer legt ein Unternehmer unter „Benutzer“ an. Beim ersten Start gibt es das Konto „admin“
# mit dem Startpasswort aus RK_PASSWORT (docker-compose.yml); es muss bei der ersten Anmeldung
# geändert werden.
OFFEN = {"rk.anmelden", "rk.anmelden_code", "rk.microsoft_start", "rk.microsoft_zurueck", "rk.health", "rk.lokal_start",
         "rk.service_worker", "rk.offline", "static"}
OHNE_PASSWORTWECHSEL = {"rk.profil", "rk.passwort_aendern", "rk.abmelden", "rk.ueber", "rk.hilfe",
                        "rk.unterschrift_bild"}
BENUTZERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
NAME_MAX = 80  # Name einer Person (steht auf Abrechnungen und Belegen)


def startpasswort() -> str:
    return current_app.config["PASSWORT"] or ADMIN


def passwort_stimmt(n, passwort: str) -> bool:
    if n["passwort_hash"]:
        return check_password_hash(n["passwort_hash"], passwort)
    if n["benutzername"] != ADMIN:
        return False  # Konten ohne Passwort (z. B. nur Microsoft): Das Startpasswort gilt nur für „admin“
    return hmac.compare_digest(passwort.encode(), startpasswort().encode())


def ich() -> dict:
    return g.nutzer


def ist_unternehmer() -> bool:
    return bool(g.get("nutzer")) and g.nutzer["rolle"] == "unternehmer"


def ist_assistenz() -> bool:
    return bool(g.get("nutzer")) and g.nutzer["rolle"] == "assistenz"


def ist_pruefer() -> bool:
    """Wer Reisen von Mitarbeitern freigeben darf: Unternehmer und – im Auftrag – die Assistenz."""
    return ist_unternehmer() or ist_assistenz()


def darf(nutzer_id) -> bool:
    """Eigene Daten sieht und ändert jede Person, ein Unternehmer zusätzlich die aller anderen."""
    return ist_unternehmer() or nutzer_id == g.nutzer["id"]


def prueft_fuer(z: dict) -> bool:
    """Die Assistenz sieht Reisen anderer Mitarbeiter erst ab dem Festschreiben (Entwürfe bleiben privat),
    nie ihre eigenen zur Prüfung und nie die Reisen von Unternehmern."""
    if not ist_assistenz() or z["nutzer_id"] == g.nutzer["id"]:
        return False
    return ist_mitarbeiter(alle_nutzer().get(z["nutzer_id"])) and bool(
        z["festgeschrieben_am"] or z["status"] != "entwurf" or z["abrechnung_id"])


def darf_reise(z: dict) -> bool:
    return darf(z["nutzer_id"]) or prueft_fuer(z)


def nur_unternehmer(f):
    @wraps(f)
    def huelle(*args, **kwargs):
        if not ist_unternehmer():
            abort(403)
        return f(*args, **kwargs)
    return huelle


def nicht_auf_einem_pc(f):
    """Benutzerverwaltung und die Freigabe-Liste für Reisen von Mitarbeitern gibt es nur auf dem Server – auf einem
    einzelnen PC (rk/lokal.py) arbeitet nur „admin“; seine eigenen Reisen brauchen keine Freigabe."""
    @wraps(f)
    def huelle(*args, **kwargs):
        if current_app.config.get("LOKAL"):
            abort(404)
        return f(*args, **kwargs)
    return huelle


def nur_pruefer(f):
    @wraps(f)
    def huelle(*args, **kwargs):
        if not ist_pruefer():
            abort(403)
        return f(*args, **kwargs)
    return huelle


def wer_text(benutzername: str | None) -> str:
    """Name zu einem Benutzernamen für Verlauf und Freigabeliste, bei der Assistenz mit Rolle."""
    if not benutzername:
        return ""
    n = next((x for x in alle_nutzer().values() if x["benutzername"].lower() == benutzername.lower()), None)
    if n is None:
        return benutzername
    return anzeigename(n) + (" (Assistenz)" if n["rolle"] == "assistenz" else "")


def _offene_freigaben() -> list[dict]:
    """Festgeschriebene Reisen, die die angemeldete Person freigeben darf (für Menü und Freigabe-Seite)."""
    if not ist_pruefer():
        return []
    personen = alle_nutzer()
    zeilen = [dict(z) for z in verbindung().execute(
        "SELECT * FROM reisen WHERE status = 'festgeschrieben' AND abrechnung_id IS NULL ORDER BY beginn")]
    return [z for z in zeilen if ist_mitarbeiter(personen.get(z["nutzer_id"]))
            and (ist_unternehmer() or z["nutzer_id"] != g.nutzer["id"])]


def _offene_bewirtungen() -> list[dict]:
    """Festgeschriebene Bewirtungsbelege von Mitarbeitern, die die angemeldete Person freigeben darf."""
    if not ist_pruefer():
        return []
    personen = alle_nutzer()
    zeilen = [dict(z) for z in verbindung().execute(
        "SELECT * FROM bewirtungen WHERE status = 'festgeschrieben' ORDER BY tag, id")]
    return [z for z in zeilen if ist_mitarbeiter(personen.get(z["nutzer_id"]))
            and (ist_unternehmer() or z["nutzer_id"] != g.nutzer["id"])]


def _nutzer(uid):
    if uid is None:
        return None
    z = verbindung().execute("SELECT * FROM nutzer WHERE id = ?", (uid,)).fetchone()
    return dict(z) if z else None


@bp.before_app_request
def anmeldung_pruefen():
    g.nutzer = None
    if request.endpoint in OFFEN:
        return None
    n = _nutzer(session.get("uid"))
    if n is None or not n["aktiv"] or session.get("pw_v") != n["passwort_version"] or not sitzung.gueltig(n["id"]):
        session.clear()
        if request.endpoint == "rk.api_berechnen":
            return jsonify({"ok": False, "fehler": ["Bitte neu anmelden."]}), 401
        return redirect(url_for("rk.anmelden", weiter=request.full_path))
    g.nutzer = n
    if n["muss_aendern"] and not session.get("ms") and request.endpoint not in OHNE_PASSWORTWECHSEL:
        return redirect(url_for("rk.profil") + "#passwort")
    return None


# Anmeldungen stehen im Protokoll, auf der Seite „Sicherung und Protokoll“ aber in einer eigenen Liste (sonst
# verdrängen sie die Änderungen). Erfolgreiche und fehlgeschlagene Anmeldungen bleiben 12 Monate gespeichert
# (siehe ANMELDUNGEN_AUFBEWAHREN_TAGE in rk/db.py).
ANMELDE_AKTIONEN = (ANMELDUNG, FEHLVERSUCH, "Anmeldung gesperrt (zu viele Fehlversuche)",
                    "Zwei-Faktor-Code gesperrt (zu viele falsche Codes)", "Wiederherstellungscode benutzt")


def _anmelden_abschliessen(n, weiter: str, weg: str):
    session.clear()
    session.permanent = True
    session["uid"] = n["id"]
    session["pw_v"] = n["passwort_version"]
    session["sid"] = sitzung.anlegen(n["id"])
    con = verbindung()
    con.execute("UPDATE nutzer SET letzte_anmeldung = ? WHERE id = ?", (jetzt(), n["id"]))
    _protokoll_fuer(n, ANMELDUNG, {"weg": weg, "adresse": _log_text(request.remote_addr or "?")})
    con.commit()
    return redirect(sicheres_ziel(weiter, "/"))


def _fehlversuch_protokollieren(n, grund: str, weg: str, **mehr) -> None:
    """Fehlgeschlagene Anmeldung ins Protokoll (Wer: „system“, Objekt: das Konto). Einen unbekannten Benutzernamen
    speichert PauschPilot nicht – oft steht dort versehentlich das Passwort."""
    details = {"grund": grund, "weg": weg, "adresse": _log_text(request.remote_addr or "?"), **mehr}
    protokolliere(FEHLVERSUCH, n["benutzername"] if n is not None else "", details)


def sicheres_ziel(ziel: str | None, standard: str) -> str:
    """Nur Rücksprünge innerhalb von PauschPilot zulassen – nie auf eine fremde Seite.

    Erlaubt ist nur ein Pfad mit genau einem „/“ am Anfang, ohne Steuerzeichen (Tab, Zeilenumbruch …)
    und ohne „\\“. Browser machen aus „/\\x“ oder „/<Tab>/x“ sonst eine Adresse auf einem fremden Rechner."""
    ziel = ziel or ""
    if (not ziel.startswith("/") or ziel.startswith("//") or "\\" in ziel
            or any(ord(z) < 0x20 or ord(z) == 0x7F for z in ziel)):
        return standard
    try:
        teile = urlsplit(ziel)
    except ValueError:
        return standard
    if teile.scheme or teile.netloc or not teile.path.startswith("/") or teile.path.startswith("//"):
        return standard
    return ziel


def otp_aktiv(n) -> bool:
    return bool(n and n.get("otp_seit") and n.get("otp_geheimnis"))


def _protokoll_fuer(n, aktion: str, details=None):
    """Protokolleintrag im Namen einer Person, die (noch) nicht angemeldet ist."""
    vorher = g.get("nutzer")
    g.nutzer = n
    try:
        protokolliere(aktion, n["benutzername"], details)
    finally:
        g.nutzer = vorher


_VERGLEICHS_HASH = []


def _gleiche_antwortzeit(passwort: str) -> None:
    """Prüft gegen einen Platzhalter, damit man an der Antwortzeit nicht erkennt, ob es ein Konto gibt."""
    if not _VERGLEICHS_HASH:
        _VERGLEICHS_HASH.append(generate_password_hash("pauschpilot-platzhalter"))
    check_password_hash(_VERGLEICHS_HASH[0], passwort)


def _bremse():
    return current_app.extensions["pauschpilot_bremse"]


def _sperre_meldung(bis: float) -> str:
    return (f"Zu viele Fehlversuche. Aus Sicherheitsgründen ist die Anmeldung erst ab "
            f"{datetime.fromtimestamp(bis):%H:%M} Uhr wieder möglich.")


def _log_text(text: str) -> str:
    """Eingaben fürs Log ohne Steuerzeichen, damit niemand falsche Zeilen ins Log schreiben kann."""
    return "".join(z if z.isprintable() else "?" for z in text)[:64]


@bp.route("/anmelden", methods=["GET", "POST"])
def anmelden():
    if request.method == "POST":
        con = verbindung()
        benutzername = request.form.get("benutzername", "").strip()
        passwort = request.form.get("passwort", "")
        adresse = request.remote_addr or "?"
        bremse = _bremse()
        gesperrt = bremse.gesperrt_bis(benutzername, adresse)
        if gesperrt:
            # Während der Sperre wird das Passwort gar nicht erst geprüft
            flash(_sperre_meldung(gesperrt), "fehler")
            return render_template("anmelden.html", benutzername=benutzername), 429
        n = con.execute("SELECT * FROM nutzer WHERE benutzername = ?", (benutzername,)).fetchone()
        if n is None or not n["passwort_hash"]:
            _gleiche_antwortzeit(passwort)
        if n is not None and n["aktiv"] and passwort_stimmt(n, passwort):
            if not n["passwort_hash"] and startpasswort_unsicher(startpasswort()):
                flash(f"Das Startpasswort ist zu einfach oder öffentlich bekannt. Trag in der docker-compose.yml bei "
                      f"RK_PASSWORT ein eigenes Startpasswort mit mindestens {STARTPASSWORT_MIN} Zeichen ein und "
                      "starte das Projekt neu.", "fehler")
                return render_template("anmelden.html", benutzername=benutzername)
            if n["ms_nur"] and n["benutzername"] != ADMIN:
                flash("Für dein Konto ist nur die Anmeldung mit Microsoft eingerichtet. "
                      + ("Bitte nutze „Mit Microsoft anmelden“." if entra.aktiv() else
                         "Sie ist auf diesem Server gerade nicht eingerichtet – wende dich an deinen Arbeitgeber."),
                      "fehler")
                return render_template("anmelden.html", benutzername=benutzername)
            bremse.erfolg(benutzername, adresse)
            weiter = sicheres_ziel(request.args.get("weiter"), "/")
            if otp_aktiv(dict(n)):
                # Zweiter Schritt: Passwort stimmt, jetzt fehlt noch der Code aus der App
                session.clear()
                session["zf_uid"] = n["id"]
                session["zf_pw_v"] = n["passwort_version"]
                session["zf_zeit"] = int(time.time())
                session["zf_weiter"] = weiter
                return redirect(url_for("rk.anmelden_code"))
            return _anmelden_abschliessen(n, weiter, "Passwort" if n["passwort_hash"] else "Startpasswort")
        current_app.logger.warning("Anmeldung fehlgeschlagen: Benutzername %r, Adresse %s",
                                   _log_text(benutzername), _log_text(adresse))
        _fehlversuch_protokollieren(n, "Benutzername unbekannt" if n is None else
                                    "Zugang deaktiviert" if not n["aktiv"] else "Passwort falsch", "Passwort")
        con.commit()
        gesperrt = bremse.fehlversuch(benutzername, adresse)
        if gesperrt:
            bis = datetime.fromtimestamp(gesperrt).strftime("%Y-%m-%dT%H:%M:%S")
            protokolliere("Anmeldung gesperrt (zu viele Fehlversuche)", _log_text(benutzername),
                          {"adresse": _log_text(adresse), "bis": bis})
            con.commit()
            current_app.logger.warning("Anmeldung für %r von %s bis %s gesperrt", _log_text(benutzername),
                                       _log_text(adresse), bis)
            flash(_sperre_meldung(gesperrt), "fehler")
            return render_template("anmelden.html", benutzername=benutzername), 429
        flash("Benutzername oder Passwort stimmt nicht.", "fehler")
        return render_template("anmelden.html", benutzername=benutzername)
    for schluessel in ("zf_uid", "zf_pw_v", "zf_zeit", "zf_weiter"):
        session.pop(schluessel, None)
    # Auf einem einzelnen PC braucht „admin“ diese Seite nicht (Start-Link) – hier melden sich andere Benutzer an
    return render_template("anmelden.html", benutzername="")


# ---------------------------------------------------------------- Betrieb auf einem einzelnen PC: Start-Link
# Nur ohne Server (rk/lokal.py): Beim Start öffnet sich das Fenster bzw. der Browser mit /start/<schlüssel>. Den
# Schlüssel erzeugt jeder Start neu, und nur wer PauschPilot auf diesem PC gestartet hat, kennt ihn – er ersetzt für
# das Konto „admin“ Passwort und Zwei-Faktor-Code. Beim allerersten Start fragt die Seite nur nach dem Namen. Ist
# schon jemand angemeldet (z. B. eine Assistenz am selben PC), bleibt es dabei. Auf einem Server gibt es die Seite nicht.
@bp.route("/start/<schluessel>", methods=["GET", "POST"])
def lokal_start(schluessel):
    if not lokal.schluessel_stimmt(current_app, schluessel):
        abort(404)
    con = verbindung()
    n = con.execute("SELECT * FROM nutzer WHERE benutzername = ?", (ADMIN,)).fetchone()
    if n is None or not n["aktiv"] or _schon_angemeldet():
        return redirect(url_for("rk.uebersicht"))
    if n["letzte_anmeldung"] is None:  # allererster Start: nur den Namen erfragen
        if request.method != "POST":
            return render_template("lokal_start.html", name=n["name"] or "")
        name = _einzeilig(request.form.get("name", ""))[:NAME_MAX]
        if not name:
            flash("Bitte trag deinen Namen ein – er steht auf deinen Abrechnungen.", "fehler")
            return render_template("lokal_start.html", name=name)
        con.execute("UPDATE nutzer SET name = ?, muss_aendern = 0 WHERE id = ?", (name, n["id"]))
        n = con.execute("SELECT * FROM nutzer WHERE id = ?", (n["id"],)).fetchone()
        antwort = _anmelden_abschliessen(n, url_for("rk.einstellungen_seite"), "Start auf diesem PC")
        flash("Willkommen bei PauschPilot! Trag jetzt deine Firmendaten ein.", "ok")  # nach dem Leeren der Sitzung
        return antwort
    if n["muss_aendern"]:  # ein Passwort braucht „admin“ auf diesem PC nicht
        con.execute("UPDATE nutzer SET muss_aendern = 0 WHERE id = ?", (n["id"],))
        n = con.execute("SELECT * FROM nutzer WHERE id = ?", (n["id"],)).fetchone()
    return _anmelden_abschliessen(n, url_for("rk.uebersicht"), "Start auf diesem PC")


def _schon_angemeldet() -> bool:
    """Gibt es in diesem Browser bzw. Fenster schon eine gültige Anmeldung (wie in anmeldung_pruefen)?"""
    n = _nutzer(session.get("uid"))
    return bool(n and n["aktiv"] and session.get("pw_v") == n["passwort_version"] and sitzung.gueltig(n["id"]))


ZWEITER_SCHRITT_SEKUNDEN = 5 * 60


def _wartet_auf_code():
    """Person, die ihr Passwort eben richtig eingegeben hat und jetzt den Code eingeben soll – sonst None."""
    uid = session.get("zf_uid")
    if uid is None or time.time() - session.get("zf_zeit", 0) > ZWEITER_SCHRITT_SEKUNDEN:
        return None
    n = _nutzer(uid)
    if n is None or not n["aktiv"] or n["passwort_version"] != session.get("zf_pw_v") or not otp_aktiv(n):
        return None
    return n


def _otp_codes(n) -> list[str]:
    try:
        return list(json.loads(n.get("otp_codes") or "[]"))
    except ValueError:
        return []


def _otp_gesperrt_bis(n) -> str | None:
    """Uhrzeit, bis zu der nach zu vielen falschen Codes keine Eingabe angenommen wird."""
    sperre = n.get("otp_sperre")
    return sperre if sperre and sperre > jetzt() else None


def _otp_pruefen(n, eingabe: str) -> str | None:
    """Prüft einen Code aus der App oder einen Wiederherstellungscode und vermerkt ihn als benutzt.

    Gibt "app" oder "notfall" zurück, bei falschem Code None (dann zählt ein Fehlversuch)."""
    con = verbindung()
    schritt = zweifaktor.pruefe_code(n["otp_geheimnis"], eingabe, n.get("otp_schritt") or 0)
    if schritt is not None:
        con.execute("UPDATE nutzer SET otp_schritt = ?, otp_fehler = 0, otp_sperre = NULL WHERE id = ?",
                    (schritt, n["id"]))
        return "app"
    codes = _otp_codes(n)
    treffer = zweifaktor.pruefe_wiederherstellung(eingabe, codes)
    if treffer is not None:
        del codes[treffer]
        con.execute("UPDATE nutzer SET otp_codes = ?, otp_fehler = 0, otp_sperre = NULL WHERE id = ?",
                    (json.dumps(codes), n["id"]))
        _protokoll_fuer(n, "Wiederherstellungscode benutzt", {"übrig": len(codes)})
        n["otp_codes"] = json.dumps(codes)
        return "notfall"
    fehler = (n.get("otp_fehler") or 0) + 1
    if fehler >= zweifaktor.MAX_FEHLER:
        bis = (datetime.now() + timedelta(minutes=zweifaktor.SPERRE_MINUTEN)).strftime("%Y-%m-%dT%H:%M:%S")
        con.execute("UPDATE nutzer SET otp_fehler = 0, otp_sperre = ? WHERE id = ?", (bis, n["id"]))
        _protokoll_fuer(n, "Zwei-Faktor-Code gesperrt (zu viele falsche Codes)", {"bis": bis})
    else:
        con.execute("UPDATE nutzer SET otp_fehler = ? WHERE id = ?", (fehler, n["id"]))
    return None


def _sperr_text(bis: str) -> str:
    return (f"Zu viele falsche Codes. Aus Sicherheitsgründen geht die Eingabe erst ab {bis[11:16]} Uhr wieder.")


@bp.route("/anmelden/code", methods=["GET", "POST"])
def anmelden_code():
    """Zweiter Schritt der Anmeldung: Code aus der Authenticator-App oder ein Wiederherstellungscode."""
    if session.get("uid") is not None and "zf_uid" not in session:
        return redirect(url_for("rk.uebersicht"))  # schon angemeldet, z. B. nach „Zurück“ im Browser
    n = _wartet_auf_code()
    if n is None:
        session.clear()
        flash("Bitte melde dich erneut an.", "fehler")
        return redirect(url_for("rk.anmelden"))
    if request.method == "POST":
        con = verbindung()
        gesperrt = _otp_gesperrt_bis(n)
        if gesperrt:
            flash(_sperr_text(gesperrt), "fehler")
            return render_template("anmelden_code.html")
        art = _otp_pruefen(n, request.form.get("code", ""))
        if not art:
            _fehlversuch_protokollieren(n, "Zwei-Faktor-Code falsch", "Passwort und Zwei-Faktor-Code")
        con.commit()
        if art:
            weiter = session.get("zf_weiter") or "/"
            antwort = _anmelden_abschliessen(n, weiter, "Passwort und Zwei-Faktor-Code" if art == "app"
                                             else "Passwort und Wiederherstellungscode")
            if art == "notfall":
                rest = len(_otp_codes(n))
                flash(f"Du hast dich mit einem Wiederherstellungscode angemeldet. Er gilt jetzt nicht mehr, "
                      f"es {'ist' if rest == 1 else 'sind'} noch {rest} übrig. Richte die Zwei-Faktor-Anmeldung "
                      "im Profil neu ein, falls du dein Handy nicht mehr hast.", "warn")
            return antwort
        time.sleep(1)  # bremst Durchprobieren
        gesperrt = _otp_gesperrt_bis(_nutzer(n["id"]))
        flash(_sperr_text(gesperrt) if gesperrt else "Der Code stimmt nicht. Nimm den aktuellen Code aus deiner App "
              "oder einen deiner Wiederherstellungscodes.", "fehler")
    return render_template("anmelden_code.html")


@bp.route("/anmelden/microsoft/start")
def microsoft_start():
    if not entra.aktiv():
        abort(404)
    return redirect(entra.start_adresse(sicheres_ziel(request.args.get("weiter"), "/")))


@bp.route("/anmelden/microsoft")
def microsoft_zurueck():
    """Hierher schickt Microsoft den Browser nach der Anmeldung zurück (Umleitungs-URI)."""
    if not entra.aktiv():
        abort(404)
    try:
        angaben = entra.abschliessen(request.args)
    except entra.Fehler as grund:
        flash(str(grund), "fehler")
        return redirect(url_for("rk.anmelden"))
    n = _microsoft_konto(angaben)
    if n is None:
        return redirect(url_for("rk.anmelden"))
    antwort = _anmelden_abschliessen(n, angaben["weiter"], "Microsoft")
    session["ms"] = True  # ohne PauschPilot-Zwei-Faktor-Code und ohne Pflicht zum Passwortwechsel
    return antwort


def _microsoft_konto(angaben: dict):
    """Findet das PauschPilot-Konto zum Microsoft-Konto: erst über die verknüpfte Objekt-ID, sonst über die
    eingetragene Microsoft-Adresse (dann wird die Objekt-ID verknüpft). Ohne Eintrag kein Zugang."""
    con = verbindung()
    z = con.execute("SELECT * FROM nutzer WHERE ms_oid = ? AND ms_adresse != ''", (angaben["oid"],)).fetchone()
    n = dict(z) if z else None
    if n is None and angaben["adressen"]:
        platz = ", ".join("?" * len(angaben["adressen"]))
        treffer = [dict(z) for z in con.execute(
            f"SELECT * FROM nutzer WHERE ms_adresse != '' AND lower(ms_adresse) IN ({platz})", angaben["adressen"])]
        if len(treffer) == 1 and treffer[0]["ms_oid"] and treffer[0]["ms_oid"] != angaben["oid"]:
            current_app.logger.warning("Microsoft-Anmeldung: %s gehört zu einem anderen Microsoft-Konto als verknüpft",
                                       _log_text(angaben["anzeige"]))
            _fehlversuch_protokollieren(treffer[0], "Microsoft-Konto gehört nicht zu dieser Person", "Microsoft",
                                        microsoft=_log_text(angaben["anzeige"]))
            con.commit()
            flash(f"Die Adresse {angaben['anzeige']} ist in PauschPilot mit einem anderen Microsoft-Konto verknüpft. "
                  "Wende dich bitte an deinen Arbeitgeber.", "fehler")
            return None
        if len(treffer) == 1:
            n = treffer[0]
            con.execute("UPDATE nutzer SET ms_oid = ? WHERE id = ?", (angaben["oid"], n["id"]))
            protokolliere("Microsoft-Konto verknüpft", n["benutzername"], {"adresse": angaben["anzeige"]})
            con.commit()
    if n is None:
        current_app.logger.warning("Microsoft-Anmeldung: %s ist nicht freigeschaltet", _log_text(angaben["anzeige"]))
        _fehlversuch_protokollieren(None, "Microsoft-Konto nicht freigeschaltet", "Microsoft",
                                    microsoft=_log_text(angaben["anzeige"]))
        con.commit()
        flash(f"Das Microsoft-Konto {angaben['anzeige']} ist in PauschPilot nicht freigeschaltet. Wende dich bitte an "
              "deinen Arbeitgeber.", "fehler")
        return None
    if not n["aktiv"]:
        _fehlversuch_protokollieren(n, "Zugang deaktiviert", "Microsoft")
        con.commit()
        flash("Dein Zugang zu PauschPilot ist deaktiviert. Wende dich bitte an deinen Arbeitgeber.", "fehler")
        return None
    return n


@bp.route("/abmelden", methods=["GET", "POST"])
def abmelden():
    """Abmelden nur per Knopf (POST mit Prüfzeichen) – ein Link auf einer fremden Seite meldet niemanden ab."""
    if request.method != "POST":
        return redirect(url_for("rk.uebersicht"))
    sitzung.beenden()  # auch eine kopierte Kopie des Cookies gilt danach nicht mehr
    verbindung().commit()
    session.clear()
    return redirect(url_for("rk.anmelden"))


@bp.route("/abmelden/andere", methods=["POST"])
def abmelden_andere():
    """Auf allen anderen Geräten und Browsern abmelden – z. B. nach einer Anmeldung auf einem fremden Rechner."""
    n = ich()
    anzahl = sitzung.alle_beenden(n["id"], ausser_eigener=True)
    protokolliere("Auf anderen Geräten abgemeldet", n["benutzername"], {"anzahl": anzahl})
    verbindung().commit()
    flash("Du bist jetzt überall sonst abgemeldet." if anzahl else "Du warst nirgendwo sonst angemeldet.", "ok")
    return redirect(url_for("rk.profil") + "#anmeldungen")


@bp.route("/passwort", methods=["POST"])
def passwort_aendern():
    f = request.form
    n = ich()
    ziel = url_for("rk.profil") + "#passwort"
    if n["ms_nur"]:
        flash("Du meldest dich mit Microsoft an – ein Passwort für PauschPilot gibt es für dein Konto nicht.", "fehler")
        return redirect(url_for("rk.profil"))
    if not passwort_stimmt(n, f.get("alt", "")):
        time.sleep(1)
        flash("Das aktuelle Passwort stimmt nicht. Das Passwort wurde nicht geändert.", "fehler")
        return redirect(ziel)
    neu = f.get("neu", "")
    if len(neu) < 8:
        flash("Das neue Passwort muss mindestens 8 Zeichen lang sein.", "fehler")
        return redirect(ziel)
    if neu != f.get("neu2", ""):
        flash("Die beiden neuen Passwörter stimmen nicht überein.", "fehler")
        return redirect(ziel)
    if neu == f.get("alt", ""):
        flash("Das neue Passwort muss sich vom bisherigen unterscheiden.", "fehler")
        return redirect(ziel)
    version = n["passwort_version"] + 1
    con = verbindung()
    con.execute("UPDATE nutzer SET passwort_hash = ?, passwort_version = ?, muss_aendern = 0 WHERE id = ?",
                (generate_password_hash(neu), version, n["id"]))
    sitzung.alle_beenden(n["id"], ausser_eigener=True)
    protokolliere("Passwort geändert", n["benutzername"])
    con.commit()
    session.permanent = True
    session["pw_v"] = version
    flash("Passwort geändert. Auf anderen Geräten musst du dich neu anmelden.", "ok")
    return redirect(ziel)


@bp.route("/health")
def health():
    """Statusabfrage für Docker und Überwachung: „ok“ nur, wenn auch die Datenbank antwortet, sonst 503."""
    try:
        verbindung().execute("SELECT 1").fetchone()
    except Exception as fehler:  # noqa: BLE001 – jede Störung der Datenbank zählt als „nicht gesund“
        current_app.logger.warning("Statusabfrage: Datenbank antwortet nicht: %s", fehler)
        return Response("Datenbank nicht erreichbar", status=503, mimetype="text/plain")
    return "ok"


# ---------------------------------------------------------------- App auf dem Handy
@bp.route("/sw.js")
def service_worker():
    """Helfer im Browser für die App auf dem Handy (rk/static/sw.js). Er liegt unter /sw.js statt unter /static/,
    weil er nur für Seiten unterhalb seiner eigenen Adresse gilt. Der Browser soll ihn nicht zwischenspeichern,
    damit eine neue Version gleich ankommt."""
    from . import VERSION
    text = (Path(current_app.static_folder) / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", VERSION)
    antwort = Response(text, mimetype="text/javascript")
    antwort.headers["Cache-Control"] = "no-cache"
    return antwort


@bp.route("/offline")
def offline():
    """Seite „Keine Verbindung“: Der Helfer im Browser holt sie einmal und zeigt sie, wenn der Server nicht antwortet."""
    return render_template("offline.html")


@bp.app_context_processor
def marke_kontext():
    e = einstellungen()
    pfad = marke.logo_pfad("kopf", e)
    n = g.get("nutzer")
    name = anzeigename(n) if n else ""
    teile = (n.get("name") or "").split() if n else []
    kuerzel = "".join(t[0] for t in teile[:2]).upper() if teile else name[:2].upper()
    return {
        "marke": {"firma": e.get("firma", ""), "logo": pfad is not None, "v": marke.version(pfad)},
        "nutzer": {"name": name, "kuerzel": kuerzel, "rolle": ROLLEN.get(n["rolle"], "") if n else "",
                   "unternehmer": bool(n) and n["rolle"] == "unternehmer",
                   "muss_aendern": bool(n) and bool(n["muss_aendern"])} if n else None,
        "ist_unternehmer": ist_unternehmer(),
        "ist_assistenz": ist_assistenz(),
        "ist_pruefer": ist_pruefer(),
        "freigabe_anzahl": len(_offene_freigaben()) + len(_offene_bewirtungen()) if n else 0,
        "bw_status_info": bw.STATUS,
        "wer_text": wer_text,
        "nutzer_id_ich": n["id"] if n else None,
        "farben_css": farben.css(e),
        "status_info": STATUS,
        "kopffarbe": farben.kopffarbe(e),
        "tipp": _tipp_funktion(n),
        "tipps_an": _tipps_an(n),
    }


def _tipps_an(n) -> bool:
    """Hinweise (i) an den Feldern: Standard an, jede Person kann sie im Profil ausschalten."""
    return not n or bool(n.get("tipps", 1))


def _tipp_funktion(n):
    """`{{ tipp("reise.beginn") }}` im Template setzt hinter ein Feld ein (i), das beim Antippen den Text aus
    rk/tipps.py zeigt. Ohne Hinweise (im Profil ausgeschaltet) kommt nichts heraus. Der Text wird immer escaped."""
    an = _tipps_an(n)
    zaehler = [0]

    def tipp(schluessel: str, variante: str | None = None, **werte) -> Markup:
        if not an:
            return Markup("")
        text = tipps.text(schluessel, variante, **werte)
        zaehler[0] += 1
        return Markup('<span class="tipp"><button type="button" class="tipp-knopf" aria-expanded="false" '
                      'aria-controls="tipp-{nr}" aria-label="Hinweis anzeigen">i</button>'
                      '<span class="tipp-text" id="tipp-{nr}" role="tooltip">{text}</span></span>'
                      ).format(nr=zaehler[0], text=text)

    return tipp


@bp.app_errorhandler(403)
def verboten(_fehler):
    return render_template("fehler.html", titel="Kein Zugriff",
                           text="Diese Seite oder Aktion ist für deine Rolle nicht freigegeben."), 403


@bp.app_errorhandler(404)
def nicht_gefunden(_fehler):
    return render_template("fehler.html", titel="Nicht gefunden",
                           text="Diese Seite oder dieser Eintrag existiert nicht (mehr)."), 404


@bp.app_errorhandler(413)
def zu_gross(_fehler):
    if request.endpoint == "rk.sicherung_wiederherstellen" and request.max_content_length == sicherung.MAX_UPLOAD:
        grenze = sicherung.MAX_UPLOAD  # gilt nur für angemeldete Unternehmer, siehe sicherung.einrichten
        text = f"Eine Sicherung darf beim Einspielen höchstens {sicherung.groesse_text(grenze)} groß sein."
    else:
        grenze = current_app.config["MAX_CONTENT_LENGTH"]
        text = f"Die Datei ist zu groß. Erlaubt sind höchstens {sicherung.groesse_text(grenze)}."
    return render_template("fehler.html", titel="Datei zu groß", text=text), 413


@bp.route("/logo/<art>")
def logo(art):
    if art not in marke.ARTEN:
        abort(404)
    pfad = marke.logo_pfad(art)
    if pfad is None:
        abort(404)
    antwort = send_file(pfad, mimetype=marke.MIME.get(pfad.suffix.lower(), "application/octet-stream"),
                        max_age=0)
    # Ein SVG-Logo direkt aufgerufen darf weder Skripte ausführen noch Formulare abschicken (sandbox)
    antwort.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                                                  "form-action 'none'; frame-ancestors 'self'; sandbox")
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    return antwort


# ---------------------------------------------------------------- Benutzerverwaltung
def _aktive_unternehmer(ohne_id: int | None = None) -> int:
    return verbindung().execute("SELECT COUNT(*) FROM nutzer WHERE rolle = 'unternehmer' AND aktiv = 1 AND id != ?",
                                (ohne_id or -1,)).fetchone()[0]


def _microsoft_angaben(f, uid=None, benutzername="") -> tuple[str, int, str | None]:
    """Microsoft-Adresse und „nur Microsoft“ aus dem Formular, mit Fehlertext. „admin“ behält immer das Passwort."""
    adresse = f.get("ms_adresse", "").strip().lower()
    nur = 1 if adresse and f.get("ms_nur") == "1" and benutzername != ADMIN else 0
    if adresse and not entra.ADRESSE.fullmatch(adresse):
        return adresse, nur, "Die Microsoft-Adresse sieht nicht wie eine E-Mail-Adresse aus, z. B. erika@firma.de."
    if adresse and verbindung().execute("SELECT 1 FROM nutzer WHERE lower(ms_adresse) = ? AND id != ?",
                                        (adresse, uid or 0)).fetchone():
        return adresse, nur, f"Die Microsoft-Adresse {adresse} ist schon bei einem anderen Benutzer eingetragen."
    return adresse, nur, None


def _neues_passwort_pruefen(pw: str, pw2: str) -> str | None:
    if len(pw) < 8:
        return "Das Startpasswort muss mindestens 8 Zeichen lang sein."
    if pw != pw2:
        return "Die beiden Passwörter stimmen nicht überein."
    return None


@bp.route("/benutzer", methods=["GET", "POST"])
@nicht_auf_einem_pc
@nur_unternehmer
def benutzer():
    con = verbindung()
    werte = {"benutzername": "", "name": "", "rolle": "nutzer", "ms_adresse": "", "ms_nur": 0}
    if request.method == "POST":
        f = request.form
        werte = {"benutzername": f.get("benutzername", "").strip().lower(), "name": _einzeilig(f.get("name", ""))[:NAME_MAX],
                 "rolle": f.get("rolle") if f.get("rolle") in ROLLEN else "nutzer"}
        werte["ms_adresse"], werte["ms_nur"], ms_fehler = _microsoft_angaben(f, benutzername=werte["benutzername"])
        fehler = []
        if not BENUTZERNAME.match(werte["benutzername"]):
            fehler.append("Der Benutzername braucht 2 bis 32 Zeichen: Kleinbuchstaben, Ziffern, Punkt, Binde- oder "
                          "Unterstrich, ohne Leerzeichen.")
        elif con.execute("SELECT 1 FROM nutzer WHERE benutzername = ?", (werte["benutzername"],)).fetchone():
            fehler.append(f"Den Benutzernamen „{werte['benutzername']}“ gibt es schon.")
        elif _frueher_vergeben(werte["benutzername"]):
            fehler.append(f"Den Benutzernamen „{werte['benutzername']}“ hatte schon ein früherer Benutzer (oder er steht "
                          "so im Protokoll). Damit Protokoll und Freigaben eindeutig bleiben, wird er nicht neu vergeben – "
                          "bitte wähle einen anderen.")
        if not werte["name"]:
            fehler.append("Bitte den Namen angeben – er steht als Reisende/r auf der Abrechnung.")
        if ms_fehler:
            fehler.append(ms_fehler)
        pw_fehler = None if werte["ms_nur"] else _neues_passwort_pruefen(f.get("passwort", ""), f.get("passwort2", ""))
        if pw_fehler:
            fehler.append(pw_fehler)
        if not fehler:
            hash_ = None if werte["ms_nur"] else generate_password_hash(f.get("passwort", ""))
            con.execute("INSERT INTO nutzer (benutzername, name, rolle, passwort_hash, muss_aendern, erstellt, "
                        "ms_adresse, ms_nur) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (werte["benutzername"], werte["name"], werte["rolle"], hash_, 0 if werte["ms_nur"] else 1,
                         jetzt(), werte["ms_adresse"], werte["ms_nur"]))
            protokolliere("Benutzer angelegt", werte["benutzername"],
                          {"name": werte["name"], "rolle": werte["rolle"], "microsoft": werte["ms_adresse"] or None,
                           "nur_microsoft": bool(werte["ms_nur"])})
            con.commit()
            if werte["ms_nur"]:
                flash(f"Benutzer „{werte['benutzername']}“ angelegt. Die Person meldet sich mit ihrem Microsoft-Konto "
                      f"{werte['ms_adresse']} an.", "ok")
            else:
                flash(f"Benutzer „{werte['benutzername']}“ angelegt. Gib das Startpasswort persönlich weiter – "
                      "bei der ersten Anmeldung muss es geändert werden.", "ok")
            return redirect(url_for("rk.benutzer"))
        for text in fehler:
            flash(text, "fehler")
    liste = [dict(z) for z in con.execute(
        "SELECT n.*, (SELECT COUNT(*) FROM reisen r WHERE r.nutzer_id = n.id) AS reisen, "
        "(SELECT COUNT(*) FROM abrechnungen a WHERE a.nutzer_id = n.id) AS abrechnungen "
        "FROM nutzer n ORDER BY n.aktiv DESC, CASE n.rolle WHEN 'unternehmer' THEN 0 WHEN 'assistenz' THEN 1 ELSE 2 END, "
        "n.name, n.benutzername")]
    return render_template("benutzer.html", liste=liste, werte=werte, rollen=ROLLEN,
                           ms_ruecksprung=entra.ruecksprung() if entra.aktiv() else "")


@bp.route("/benutzer/<int:uid>", methods=["GET", "POST"])
@nicht_auf_einem_pc
@nur_unternehmer
def benutzer_bearbeiten(uid):
    con = verbindung()
    n = _nutzer(uid)
    if n is None:
        abort(404)
    selbst = uid == ich()["id"]
    if request.method == "POST":
        f = request.form
        name = _einzeilig(f.get("name", ""))[:NAME_MAX]
        rolle = f.get("rolle") if f.get("rolle") in ROLLEN else n["rolle"]
        aktiv = 1 if f.get("aktiv") else 0
        if selbst:
            rolle, aktiv = n["rolle"], 1  # eigene Rolle und Sperre nicht änderbar (Schutz vor Aussperren)
        if not name:
            flash("Bitte den Namen angeben.", "fehler")
            return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
        if (rolle != "unternehmer" or not aktiv) and n["rolle"] == "unternehmer" and _aktive_unternehmer(uid) == 0:
            flash("Es muss mindestens ein aktiver Unternehmer bleiben, sonst kann niemand mehr Benutzer verwalten.",
                  "fehler")
            return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
        pw = f.get("passwort", "")
        if pw and selbst:
            flash("Dein eigenes Passwort änderst du im Profil. Es wurde nichts geändert.", "fehler")
            return redirect(url_for("rk.profil") + "#passwort")
        pw_fehler = _neues_passwort_pruefen(pw, f.get("passwort2", "")) if pw else None
        if pw_fehler:
            flash(pw_fehler + " Es wurde nichts geändert.", "fehler")
            return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
        ms_adresse, ms_nur, ms_fehler = n["ms_adresse"] or "", n["ms_nur"], None
        if f.get("ms_feld"):  # nur wenn das Formular den Abschnitt „Anmeldung mit Microsoft“ enthält
            ms_adresse, ms_nur, ms_fehler = _microsoft_angaben(f, uid, n["benutzername"])
        if not ms_fehler and n["ms_nur"] and not ms_nur and not n["passwort_hash"] and not pw:
            ms_fehler = ("Für die Anmeldung mit Passwort braucht die Person ein Startpasswort. "
                         + ("Bitte trag unten eins ein." if not selbst else "Das vergibt ein anderer Unternehmer."))
        if ms_fehler:
            flash(ms_fehler + " Es wurde nichts geändert.", "fehler")
            return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
        if ms_nur:
            pw = ""  # bei „nur Microsoft“ gibt es kein Passwort
        ms_geaendert = ms_adresse != (n["ms_adresse"] or "") or ms_nur != n["ms_nur"]
        aenderung = {"name": name, "rolle": rolle, "aktiv": aktiv}
        con.execute("UPDATE nutzer SET name = ?, rolle = ?, aktiv = ?, "
                    "passwort_version = passwort_version + ? WHERE id = ?",
                    (name, rolle, aktiv, 1 if (not aktiv and n["aktiv"]) else 0, uid))
        if pw:
            con.execute("UPDATE nutzer SET passwort_hash = ?, passwort_version = passwort_version + 1, "
                        "muss_aendern = 1 WHERE id = ?", (generate_password_hash(pw), uid))
            aenderung["passwort"] = "neu gesetzt"
        otp_weg = bool(f.get("otp_zuruecksetzen")) and not selbst and otp_aktiv(n)
        if otp_weg:  # z. B. Handy verloren und keine Wiederherstellungscodes mehr
            con.execute(f"UPDATE nutzer SET {OTP_AUS}, passwort_version = passwort_version + 1 WHERE id = ?", (uid,))
            aenderung["zwei_faktor"] = "zurückgesetzt"
        if ms_geaendert:
            # Neue Adresse: Verknüpfung lösen, beim nächsten Anmelden wird neu verknüpft
            con.execute("UPDATE nutzer SET ms_adresse = ?, ms_nur = ?, ms_oid = CASE WHEN ? THEN NULL ELSE ms_oid END "
                        "WHERE id = ?", (ms_adresse, ms_nur, ms_adresse != (n["ms_adresse"] or ""), uid))
            if ms_nur and not n["ms_nur"]:
                # Nur noch Microsoft: Passwort und PauschPilot-Zwei-Faktor entfallen
                con.execute(f"UPDATE nutzer SET passwort_hash = NULL, muss_aendern = 0, {OTP_AUS}, "
                            "passwort_version = passwort_version + ? WHERE id = ?", (0 if selbst else 1, uid))
            aenderung["microsoft"] = {"adresse": ms_adresse or None, "nur_microsoft": bool(ms_nur)}
        if pw or otp_weg or (not aktiv and n["aktiv"]) or ms_geaendert:
            sitzung.alle_beenden(uid, ausser_eigener=selbst)  # die Person muss sich neu anmelden
        protokolliere("Benutzer geändert", n["benutzername"],
                      {"vorher": {k: n[k] for k in ("name", "rolle", "aktiv")}, "nachher": aenderung})
        con.commit()
        flash(f"Benutzer „{n['benutzername']}“ gespeichert."
              + (" Das neue Passwort muss bei der nächsten Anmeldung geändert werden." if pw else "")
              + (" Die Zwei-Faktor-Anmeldung ist ausgeschaltet; die Person kann sie im Profil neu einrichten."
                 if otp_weg else ""), "ok")
        return redirect(url_for("rk.benutzer"))
    anzahl = _benutzer_belegt(uid, n["benutzername"])
    return render_template("benutzer_bearbeiten.html", n=n, selbst=selbst, rollen=ROLLEN, admin=ADMIN,
                           loeschbar=not selbst and anzahl == 0, anzahl=anzahl, otp=otp_aktiv(n),
                           hat_unterschrift=unterschrift.hochgeladen_am(uid) is not None)


def _benutzer_belegt(uid: int, benutzername: str) -> int:
    """Wie oft ein Benutzer in Reisen, Abrechnungen und Bewirtungsbelegen vorkommt – als reisende oder bewirtende
    Person oder als die Person, die freigegeben oder storniert hat (das steht mit dem Benutzernamen im Verlauf und auf
    dem PDF). Solche Benutzer werden nicht gelöscht, nur deaktiviert."""
    return verbindung().execute(
        "SELECT (SELECT COUNT(*) FROM reisen WHERE nutzer_id = :id OR freigegeben_von = :n COLLATE NOCASE"
        "        OR storniert_von = :n COLLATE NOCASE)"
        " + (SELECT COUNT(*) FROM abrechnungen WHERE nutzer_id = :id)"
        " + (SELECT COUNT(*) FROM bewirtungen WHERE nutzer_id = :id OR freigegeben_von = :n COLLATE NOCASE"
        "        OR storniert_von = :n COLLATE NOCASE)", {"id": uid, "n": benutzername}).fetchone()[0]


def _frueher_vergeben(benutzername: str) -> bool:
    """Gab es den Benutzernamen schon einmal (ein gelöschter Benutzer)? Dann wird er nicht neu vergeben: Protokoll,
    Anmeldungen, Freigaben und Stornos nennen Personen mit dem Benutzernamen – ein neuer Benutzer gleichen Namens
    stünde sonst plötzlich für das, was der frühere getan hat."""
    return verbindung().execute(
        "SELECT 1 FROM protokoll WHERE (aktion = 'Benutzer gelöscht' AND objekt = :n COLLATE NOCASE)"
        "   OR nutzer = :n COLLATE NOCASE"
        " UNION SELECT 1 FROM reisen WHERE freigegeben_von = :n COLLATE NOCASE OR storniert_von = :n COLLATE NOCASE"
        " UNION SELECT 1 FROM bewirtungen WHERE freigegeben_von = :n COLLATE NOCASE OR storniert_von = :n COLLATE NOCASE"
        " LIMIT 1", {"n": benutzername}).fetchone() is not None


@bp.route("/benutzer/<int:uid>/loeschen", methods=["POST"])
@nicht_auf_einem_pc
@nur_unternehmer
def benutzer_loeschen(uid):
    con = verbindung()
    n = _nutzer(uid)
    if n is None:
        abort(404)
    belegt = _benutzer_belegt(uid, n["benutzername"])
    if uid == ich()["id"] or belegt:
        flash("Dieser Benutzer kommt in Reisen, Abrechnungen oder Bewirtungsbelegen vor (auch als Person, die "
              "freigegeben oder storniert hat) und bleibt deshalb erhalten. Du kannst ihn stattdessen deaktivieren."
              if belegt else "Du kannst dich nicht selbst löschen.", "fehler")
        return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
    if n["rolle"] == "unternehmer" and n["aktiv"] and _aktive_unternehmer(uid) == 0:
        flash("Es muss mindestens ein aktiver Unternehmer bleiben.", "fehler")
        return redirect(url_for("rk.benutzer_bearbeiten", uid=uid))
    con.execute("DELETE FROM nutzer WHERE id = ?", (uid,))
    unterschrift.loeschen(uid)
    protokolliere("Benutzer gelöscht", n["benutzername"], {"name": n["name"], "rolle": n["rolle"]})
    con.commit()
    flash(f"Benutzer „{n['benutzername']}“ gelöscht.", "ok")
    return redirect(url_for("rk.benutzer"))


# ---------------------------------------------------------------- Übersicht
def _personenwahl(wert: str | None, merken: bool = True):
    """Für Unternehmer: wessen Reisen? ich | mitarbeiter | alle | <id>. Liefert (Schlüssel, IDs, Titel).

    Ohne Angabe gilt die zuletzt gewählte Person (in der Sitzung gemerkt), damit die Auswahl nach
    „Zurück“, Speichern oder dem Wechsel zwischen Reisen und Abrechnung erhalten bleibt."""
    me = ich()
    if not ist_unternehmer():
        return "ich", [me["id"]], None
    if wert is None:
        wert = session.get("wer", "ich")
    personen = alle_nutzer()
    if wert == "mitarbeiter":
        ergebnis = wert, [i for i, n in personen.items() if ist_mitarbeiter(n)], "alle Mitarbeiter"
    elif wert == "alle":
        ergebnis = wert, list(personen), "alle Personen"
    elif wert and wert.isdigit() and int(wert) in personen and int(wert) != me["id"]:
        ergebnis = wert, [int(wert)], anzeigename(personen[int(wert)])
    else:
        ergebnis = "ich", [me["id"]], None
    if merken:
        session["wer"] = ergebnis[0]
    return ergebnis


def _ansicht_fuer(nutzer_id: int) -> str | None:
    """Übersicht nach Speichern oder Zurück: die gemerkte Auswahl, wenn die Reise darin vorkommt,
    sonst die Person der Reise."""
    if not ist_unternehmer():
        return None
    aktuell, ids, _ = _personenwahl(None, merken=False)
    if nutzer_id in ids:
        return aktuell
    return "ich" if nutzer_id == ich()["id"] else str(nutzer_id)


def _andere_personen() -> list[dict]:
    """Alle anderen Benutzer (für Auswahllisten eines Unternehmers)."""
    if not ist_unternehmer():
        return []
    return [dict(n, anzeige=anzeigename(n)) for n in alle_nutzer().values() if n["id"] != ich()["id"]]


@bp.route("/")
def uebersicht():
    heute = date.today()
    jahr = request.args.get("jahr", type=int) or heute.year
    wer, ids, wer_titel = _personenwahl(request.args.get("wer"))
    eintraege = alle_reisen(nutzer=ids, mit_storniert=True)
    personen = alle_nutzer()
    namen = {i: anzeigename(n) for i, n in personen.items()}
    jahre = sorted({int(x["daten"]["ende"][:4]) for x in eintraege} | {heute.year}, reverse=True)
    con = verbindung()
    abrechnungen = {z["id"]: dict(z) for z in con.execute("SELECT * FROM abrechnungen")}

    monate = {}
    summe = {"vma": 0, "fahrt": 0, "gesamt": 0, "offen": 0, "anzahl": 0, "uebernachtung": 0}
    for x in eintraege:
        ende = x["daten"]["ende"]
        if int(ende[:4]) != jahr:
            continue
        m = int(ende[5:7])
        monate.setdefault(m, []).append(x)
        if x["status"] == "storniert":
            continue  # bleibt sichtbar, zählt aber nirgends mit
        s = (x["ergebnis"] or {}).get("summen", {})
        summe["vma"] += s.get("vma", 0)
        summe["fahrt"] += s.get("fahrt", 0) + s.get("uebernachtung", 0)
        summe["uebernachtung"] += s.get("uebernachtung", 0)
        summe["gesamt"] += s.get("gesamt", 0)
        summe["anzahl"] += 1
        if not x["daten"].get("abrechnung_id"):
            summe["offen"] += 1

    gruppen = []
    for m in sorted(monate, reverse=True):
        reisen = sorted(monate[m], key=lambda x: x["daten"]["beginn"], reverse=True)
        gueltig = [x for x in reisen if x["status"] != "storniert"]
        abr = sorted({x["daten"]["abrechnung_id"] for x in gueltig if x["daten"].get("abrechnung_id")})
        gruppen.append({
            "monat": m, "name": monatsname(jahr, m), "reisen": reisen,
            "summe": sum((x["ergebnis"] or {}).get("summen", {}).get("gesamt", 0) for x in gueltig),
            "entwuerfe": sum(1 for x in gueltig if x["status"] == "entwurf"),
            "zur_freigabe": sum(1 for x in gueltig if x["status"] == "festgeschrieben"),
            "abrechenbar": sum(1 for x in gueltig if abrechenbar(x, personen.get(x["nutzer_id"]))),
            "abrechnungen": [abrechnungen[a] for a in abr if a in abrechnungen],
        })
    return render_template("uebersicht.html", jahr=jahr, jahre=jahre, gruppen=gruppen, summe=summe,
                           art_kurz=ART_KURZ, art_text=ART_TEXT, wer=wer, wer_titel=wer_titel, namen=namen,
                           personen=_andere_personen(), einzelperson=wer.isdigit())


# ---------------------------------------------------------------- Reise
def _einzeilig(text: str) -> str:
    """Einzeilige Felder: Zeilenumbrüche, Tabs und andere Steuerzeichen werden zu einem Leerzeichen."""
    return " ".join("".join(c if c.isprintable() else " " for c in (text or "")).split())


# Höchstlängen der Textfelder einer Reise (wie maxlength im Formular) – längere Texte sprengen sonst die PDF-Tabelle
ZIEL_MAX, ANLASS_MAX, KUNDE_MAX, NOTIZ_MAX = 120, 300, 120, 1000


def _zuzahlungen_pruefen(tage: dict) -> list[str]:
    """Zuzahlungen zu Mahlzeiten (in der Tagestabelle je Mahlzeit) prüfen und einheitlich als „2,50“ speichern.
    Leere Angaben fallen weg; eine Zuzahlung ohne angehakte Mahlzeit bleibt ohne Wirkung."""
    fehler = []
    for tag, angabe in tage.items():
        for k, feld in ZUZAHLUNG_FELD.items():
            if feld not in angabe:
                continue
            text = str(angabe.get(feld) or "").strip()
            if not text:
                del angabe[feld]
                continue
            try:
                am = f"am {datum(tag)}"
            except (TypeError, ValueError):
                am = "an einem Tag"
            try:
                wert = zahl(text)
            except ValueError:
                fehler.append(f"Die Zuzahlung zum {MAHLZEIT_TEXT[k]} {am} ist keine gültige Zahl.")
                del angabe[feld]
                continue
            if not 0 <= wert <= ZUZAHLUNG_HOECHSTENS / 100:
                fehler.append(f"Die Zuzahlung zum {MAHLZEIT_TEXT[k]} {am} muss zwischen 0 und 1.000 € liegen.")
                del angabe[feld]
                continue
            if wert:
                angabe[feld] = f"{wert:.2f}".replace(".", ",")
            else:
                del angabe[feld]
    return fehler


def _tage_bereinigen(tage: dict, von: str, bis: str) -> dict:
    """Angaben je Tag aus dem Formular auf das beschränken, was die Tagestabelle selbst sendet: Tage der Reise
    (JJJJ-MM-TT), Mahlzeiten und Nacht als Ja/Nein, das Land als Text, Zuzahlungen als kurzer Text. Alles andere –
    fremde Felder, verschachtelte Werte, Tage außerhalb der Reise – fällt weg. So wächst die Datenbank nicht durch
    untergeschobene Daten, und ein unpassender Wert führt nicht zu einem Serverfehler."""
    im_zeitraum = bool(_DATUM.fullmatch(von) and _DATUM.fullmatch(bis))
    sauber = {}
    for tag, angabe in tage.items():
        if not isinstance(angabe, dict) or not _DATUM.fullmatch(str(tag)) or (im_zeitraum and not von <= tag <= bis):
            continue
        neu = {k: bool(angabe[k]) for k in ("f", "m", "a", "u") if k in angabe}
        land = _einzeilig(angabe["land"])[:ZIEL_MAX] if isinstance(angabe.get("land"), str) else ""
        if land:
            neu["land"] = land
        for feld in ZUZAHLUNG_FELD.values():
            wert = angabe.get(feld)
            if isinstance(wert, (str, int, float)) and not isinstance(wert, bool):
                neu[feld] = str(wert)[:20]
        if neu:
            sauber[tag] = neu
    return sauber


_DATUM = re.compile(r"\d{4}-\d{2}-\d{2}")


def _formular_daten(form) -> tuple[dict, list[str]]:
    fehler = []
    bd, bz = form.get("beginn_datum", "").strip(), form.get("beginn_zeit", "").strip()
    ed, ez = form.get("ende_datum", "").strip(), form.get("ende_zeit", "").strip()
    daten = {
        "beginn": f"{bd}T{bz}", "ende": f"{ed}T{ez}",
        "ziel": _einzeilig(form.get("ziel", ""))[:ZIEL_MAX],
        "land": _einzeilig(form.get("land", INLAND))[:ZIEL_MAX] or INLAND,
        "anlass": _einzeilig(form.get("anlass", ""))[:ANLASS_MAX],
        "kunde": _einzeilig(form.get("kunde", ""))[:KUNDE_MAX],
        "ohne_uebernachtung": 1 if form.get("ohne_uebernachtung") else 0,
        "fruehstueck_inkl": 1 if form.get("fruehstueck_inkl") else 0,
        "laender_tageweise": 1 if form.get("laender_tageweise") else 0,
        "notiz": form.get("notiz", "").strip()[:NOTIZ_MAX],
    }
    try:
        daten["km"] = zahl(form.get("km"))
    except ValueError:
        daten["km"] = 0.0
        fehler.append("Die Kilometer sind keine gültige Zahl.")
    if daten["km"] < 0:
        daten["km"] = 0.0
        fehler.append("Die Kilometer dürfen nicht negativ sein.")
    elif daten["km"] > KM_HOECHSTENS:
        daten["km"] = 0.0
        fehler.append(f"Mehr als {KM_HOECHSTENS:,} km je Reise sind nicht möglich – bitte die Kilometer prüfen."
                      .replace(",", "."))
    try:
        tage = json.loads(form.get("tage_json") or "{}")
        if not isinstance(tage, dict):
            tage = {}
    except json.JSONDecodeError:
        tage = {}
    tage = _tage_bereinigen(tage, bd, ed)
    fehler += _zuzahlungen_pruefen(tage)
    daten["tage_json"] = json.dumps(tage, ensure_ascii=False)
    # Übernachtungen ohne Hotelrechnung werden je Nacht in der Tagestabelle angehakt (Schlüssel „u“)
    daten["naechte_pauschal"] = sum(1 for v in tage.values() if v.get("u"))
    # Datum und Uhrzeit nur in der Form, die Datums- und Zeitfelder senden (JJJJ-MM-TT, HH:MM). Eine leere Uhrzeit
    # wird nicht still zu 0:00 Uhr – das ergäbe z. B. aus 8 Stunden eine Abwesenheit ab Mitternacht.
    if bd and ed and not (bz and ez):
        fehler.append("Bitte die Uhrzeit für Beginn und Ende angeben.")
    else:
        try:
            b = datetime.combine(datum_streng(bd), uhrzeit_streng(bz))
            e = datetime.combine(datum_streng(ed), uhrzeit_streng(ez))
            daten["beginn"], daten["ende"] = f"{b:%Y-%m-%dT%H:%M}", f"{e:%Y-%m-%dT%H:%M}"
            if e <= b:
                fehler.append("Das Ende der Reise muss nach dem Beginn liegen.")
            elif (e - b).days > 92:
                fehler.append("Eine Reise kann höchstens drei Monate dauern.")
        except ValueError:
            fehler.append("Bitte Beginn und Ende mit Datum und Uhrzeit angeben.")
    if not daten["ziel"]:
        fehler.append("Bitte das Reiseziel angeben.")
    if not daten["anlass"]:
        fehler.append("Bitte den Anlass der Reise angeben – er gehört auf den Beleg.")
    return daten, fehler


def _vorschlaege():
    """Eingabehilfen aus früheren Reisen – für Nutzer nur aus den eigenen."""
    con = verbindung()
    filter_, werte = ("", []) if ist_unternehmer() else (" AND nutzer_id = ?", [ich()["id"]])
    out = {}
    for feld in ("ziel", "anlass", "kunde"):
        out[feld] = [z[0] for z in con.execute(
            f"SELECT {feld}, MAX(id) m FROM reisen WHERE {feld} != ''{filter_} GROUP BY {feld} "
            "ORDER BY m DESC LIMIT 40", werte)]
    return out


def _sperre_bei_aenderung():
    """Ändert die Anfrage etwas (POST), gilt ab hier die Schreibsperre – bis zum commit() oder zum Ende der Anfrage.
    So liegt zwischen „Darf ich das noch?“ und dem Speichern keine andere Änderung: Ohne Sperre könnte jemand einen
    Entwurf in genau dem Augenblick ändern oder löschen, in dem er festgeschrieben wird – die Reise wäre dann
    festgeschrieben, trüge aber andere Angaben als ihr festgehaltenes Ergebnis."""
    return schreibsperre() if request.method == "POST" else verbindung()


def _reise_laden(reise_id: int) -> dict:
    z = _sperre_bei_aenderung().execute("SELECT * FROM reisen WHERE id = ?", (reise_id,)).fetchone()
    if z is None or not darf_reise(dict(z)):
        abort(404)
    return dict(z)


def _reisender_waehlen(gewuenscht, standard: int) -> dict:
    """Reisende/r einer Reise: Nutzer immer selbst, Unternehmer dürfen eine aktive Person wählen."""
    personen = alle_nutzer()
    if ist_unternehmer() and gewuenscht is not None and gewuenscht in personen and (
            personen[gewuenscht]["aktiv"] or gewuenscht == standard):
        return personen[gewuenscht]
    return personen.get(standard) or ich()


def _reisende_liste(aktuell: int) -> list[dict]:
    """Auswahl im Formular: aktive Personen plus die aktuell eingetragene."""
    if not ist_unternehmer():
        return []
    e = einstellungen()
    return [dict(n, anzeige=anzeigename(n), an=als_arbeitnehmer(n, e)) for n in alle_nutzer().values()
            if n["aktiv"] or n["id"] == aktuell]


@bp.route("/reise/neu", methods=["GET", "POST"])
@bp.route("/reise/<int:reise_id>", methods=["GET", "POST"])
def reise(reise_id=None):
    con = verbindung()
    e = einstellungen()
    zeile = _reise_laden(reise_id) if reise_id is not None else None
    # Nur Entwürfe sind änderbar; ab dem Festschreiben gilt der gespeicherte Stand
    fest = bool(zeile and (zeile["status"] != "entwurf" or zeile["abrechnung_id"]))
    verlauf = _verlauf(reise_id) if reise_id else []
    kopie = None
    if zeile:
        # Reisende/r einer schon einmal festgeschriebenen Reise bleibt fest
        aenderbar = not verlauf and not zeile["festgeschrieben_am"]
        wunsch = request.form.get("nutzer_id", type=int) if (request.method == "POST" and aenderbar) else None
        reisender = _reisender_waehlen(wunsch, zeile["nutzer_id"])
    else:
        kopie_id = request.values.get("kopie", type=int) or request.form.get("kopie_von", type=int)
        if kopie_id:
            k = con.execute("SELECT * FROM reisen WHERE id = ?", (kopie_id,)).fetchone()
            kopie = dict(k) if k and darf(k["nutzer_id"]) else None
        wunsch = request.values.get("nutzer_id", type=int) or request.values.get("fuer", type=int)
        reisender = _reisender_waehlen(wunsch or (kopie["nutzer_id"] if kopie else None), ich()["id"])

    def formular(werte, **mehr):
        an = als_arbeitnehmer(reisender, e)
        reisende = _reisende_liste(reisender["id"])
        fest_erg = mehr.get("fest_erg")
        # Spalte „Nacht“: bei Arbeitnehmern; wer zwischen Personen wählt, sieht sie immer,
        # damit die Tabelle beim Wechsel der Person nicht springt
        mit_nacht = an or len(reisende) > 1 or bool(fest_erg and fest_erg["summen"].get("uebernachtung"))
        zurueck_url = (url_for("rk.uebersicht", jahr=werte["ende"][:4], wer=_ansicht_fuer(reisender["id"]))
                       if darf(reisender["id"]) else url_for("rk.freigabe"))
        if not darf(reisender["id"]):
            g.menue = "freigabe"  # die Assistenz kommt von der Freigabe-Liste
        return render_template("reise.html", r=werte, e=e, vorschlaege=_vorschlaege(), art_text=ART_TEXT,
                               laender=lade_pauschalen().laender_fuer(_reisejahr(werte.get("beginn"))),
                               reisender=reisender, an=an,
                               reisende=reisende, mit_nacht=mit_nacht,
                               reisender_fest=bool(verlauf) or fest or bool(zeile and zeile["festgeschrieben_am"]),
                               zurueck_url=zurueck_url, kopie=kopie, status=STATUS,
                               verrechnet=_verrechnet_liste(fest_erg) if mehr.get("fest") else [],
                               aktionen=_aktionen(zeile, verlauf) if zeile else {}, **mehr)

    if request.method == "POST":
        if zeile and not darf(zeile["nutzer_id"]):
            abort(403)  # die Assistenz prüft fremde Reisen, ändert sie aber nicht
        if fest:
            flash("Diese Reise ist festgeschrieben und kann nicht mehr geändert werden. "
                  "Du kannst sie stornieren und eine Kopie zum Korrigieren erstellen.", "fehler")
            return redirect(url_for("rk.reise", reise_id=reise_id))
        if zeile and zeile["erstattet_am"]:
            flash("Diese Reise ist als erstattet vermerkt. Nimm zuerst den Vermerk zurück, dann kannst du sie ändern.",
                  "fehler")
            return redirect(url_for("rk.reise", reise_id=reise_id))
        daten, fehler = _formular_daten(request.form)
        daten["nutzer_id"] = reisender["id"]
        if not fehler:
            try:
                alle_reisen(zusatz=daten, ohne_id=reise_id, nutzer=reisender["id"])
            except ValueError as err:
                fehler.append(str(err))
        if fehler:
            for f in fehler:
                flash(f, "fehler")
            werte = dict(daten, id=reise_id, nr=zeile["nr"] if zeile else "",
                         erstellt=zeile["erstellt"] if zeile else None,
                         erstattet_am=zeile["erstattet_am"] if zeile else None)
            return formular(werte, fest=False, fest_erg=None, verlauf=verlauf, loeschbar=False)
        spalten = ["beginn", "ende", "ziel", "land", "anlass", "kunde", "ohne_uebernachtung", "fruehstueck_inkl",
                   "laender_tageweise", "km", "naechte_pauschal", "notiz", "tage_json", "nutzer_id"]
        if zeile:
            con.execute(f"UPDATE reisen SET {', '.join(s + ' = ?' for s in spalten)}, geaendert = ? WHERE id = ?",
                        [daten[s] for s in spalten] + [jetzt(), reise_id])
            nr = zeile["nr"]
            protokolliere("Reise geändert", nr, {"vorher": {s: zeile[s] for s in spalten}, "nachher": daten})
        else:
            nr = naechste_nr(daten["beginn"])
            con.execute(f"INSERT INTO reisen (nr, {', '.join(spalten)}, erstellt, geaendert, status, kopie_von) "
                        f"VALUES (?, {', '.join('?' for _ in spalten)}, ?, ?, 'entwurf', ?)",
                        [nr] + [daten[s] for s in spalten] + [jetzt(), jetzt(), kopie["id"] if kopie else None])
            protokolliere("Reise angelegt", nr, dict(daten, kopie_von=kopie["nr"] if kopie else None))
        con.commit()
        flash(f"Reise {nr} gespeichert.", "ok")
        if request.form.get("festschreiben"):
            schreibsperre()  # der commit oben hat die Sperre gelöst – Stand unter neuer Sperre lesen
            gespeichert = con.execute("SELECT * FROM reisen WHERE nr = ?", (nr,)).fetchone()
            gespeichert = dict(gespeichert) if gespeichert is not None else None  # inzwischen gelöscht
            if gespeichert and _aktionen(gespeichert, [])["festschreiben"]:
                fehler_fest = _festschreiben(gespeichert, freigeben=False)
                con.commit()
                flash(fehler_fest or f"Reise {nr} festgeschrieben. Sie wartet jetzt auf die Freigabe.",
                      "fehler" if fehler_fest else "ok")
        fuer = reisender["id"] if ist_unternehmer() else None
        if request.form.get("weitere"):
            return redirect(url_for("rk.reise", fuer=fuer))
        return redirect(url_for("rk.uebersicht", jahr=daten["ende"][:4], wer=_ansicht_fuer(reisender["id"])) + f"#r-{nr}")

    if zeile:
        werte = dict(zeile)
        if not fest:
            werte["tage_json"] = _naechte_als_haken(werte)
    elif kopie:
        # Genaue Kopie (gleiche Tage, Mahlzeiten, Nächte) – wird erst beim Speichern als neuer Entwurf angelegt
        werte = {k: kopie[k] for k in ("beginn", "ende", "ziel", "land", "anlass", "kunde", "ohne_uebernachtung",
                                       "fruehstueck_inkl", "laender_tageweise", "km", "naechte_pauschal", "notiz")}
        werte.update(nr="", tage_json=_naechte_als_haken(kopie))
    else:
        heute = date.today().isoformat()
        werte = {"beginn": f"{heute}T07:00", "ende": f"{heute}T17:00", "land": INLAND, "ziel": "", "anlass": "",
                 "kunde": "", "ohne_uebernachtung": 0, "fruehstueck_inkl": 0, "laender_tageweise": 0, "km": 0,
                 "naechte_pauschal": 0, "notiz": "", "tage_json": "{}", "nr": ""}
        vorlage = request.args.get("vorlage", type=int)
        if vorlage:
            v = con.execute("SELECT * FROM reisen WHERE id = ?", (vorlage,)).fetchone()
            if v and darf(v["nutzer_id"]):
                if request.args.get("fuer") is None:
                    reisender = _reisender_waehlen(v["nutzer_id"], ich()["id"])
                for k in ("ziel", "land", "anlass", "kunde", "km", "fruehstueck_inkl", "notiz"):
                    werte[k] = v[k]
                # Die Vorlage kann aus einem anderen Jahr stammen: das Land auf den Eintrag stellen, der heute gilt
                # (umbenanntes Land, Stadt ohne eigenen Satz)
                p = lade_pauschalen()
                werte["land"] = p.schluessel_im_jahr(p.auswahl_jahr(date.today().year), werte["land"]) or werte["land"]
                werte["beginn"] = f"{heute}T{v['beginn'][11:16]}"
                dauer = datetime.fromisoformat(v["ende"]) - datetime.fromisoformat(v["beginn"])
                werte["ende"] = (datetime.fromisoformat(werte["beginn"]) + dauer).strftime("%Y-%m-%dT%H:%M")
    abrechnung = None
    fest_erg = None
    if fest:
        if zeile["abrechnung_id"]:
            abrechnung = con.execute("SELECT * FROM abrechnungen WHERE id = ?", (zeile["abrechnung_id"],)).fetchone()
        fest_erg = json.loads(zeile["ergebnis_json"]) if zeile["ergebnis_json"] else None
        if fest_erg and zeile["status"] != "storniert":
            # Beträge wie festgeschrieben, Hinweise aus der heutigen Prüfung mit den anderen Reisen der Person
            # (z. B. zu viel angesetzt am selben Tag, Dreimonatsfrist, verrechnete Reise storniert)
            aktuell = next((x for x in alle_reisen(nutzer=zeile["nutzer_id"]) if x["id"] == zeile["id"]), None)
            if aktuell and aktuell["fest"] and aktuell["ergebnis"]:
                fest_erg = aktuell["ergebnis"]
    bewirtungen = [dict(z, mahlzeit_text=bw.MAHLZEITEN.get(z["mahlzeit"], ""),
                        link=url_for("rk.bewirtung", bw_id=z["id"]) if darf_bewirtung(z) else None)
                   for z in bw.belege_zur_reise(zeile)] if zeile else []
    bw_offen = _bw_offen([zeile]).get(zeile["id"], []) if zeile else []
    # Kopie und Original nur nennen, wenn man sie sehen darf (die Assistenz sieht z. B. keine fremden Entwürfe)
    kopien = [dict(z) for z in con.execute("SELECT * FROM reisen WHERE kopie_von = ?", (reise_id,))
              if darf_reise(dict(z))] if reise_id else []
    quelle = con.execute("SELECT * FROM reisen WHERE id = ?", (zeile["kopie_von"],)).fetchone() \
        if zeile and zeile["kopie_von"] else None
    quelle = quelle if quelle is not None and darf_reise(dict(quelle)) else None
    return formular(werte, fest=fest, abrechnung=abrechnung, fest_erg=fest_erg, verlauf=verlauf, bewirtungen=bewirtungen,
                    bw_offen=bw_offen,
                    loeschbar=bool(zeile) and _aktionen(zeile, verlauf)["loeschen"], kopien=kopien, quelle=quelle)


def _aktionen(z: dict, verlauf: list) -> dict:
    """Was darf die angemeldete Person mit dieser Reise tun? (Ablauf: Entwurf → festgeschrieben →
    freigegeben, jederzeit Kopie; Storno durch Mitarbeiter bis zur Freigabe, durch Unternehmer bis zur Abrechnung)"""
    st = z["status"]
    u = ist_unternehmer()
    besitzer = alle_nutzer().get(z["nutzer_id"])
    mitarbeiter_reise = ist_mitarbeiter(besitzer)
    in_abrechnung = bool(z["abrechnung_id"])
    eigene = darf(z["nutzer_id"])  # eigene Reise oder Unternehmer
    # Prüfen dürfen Unternehmer und die Assistenz – diese nie ihre eigenen Reisen (Vier-Augen-Prinzip)
    pruefer = u or prueft_fuer(z)
    return {
        # Ein als erstattet vermerkter Entwurf ist nicht mehr änderbar – zuerst den Vermerk zurücknehmen
        "bearbeiten": eigene and st == "entwurf" and not in_abrechnung and not z["erstattet_am"],
        # Mitarbeiter-Reisen werden festgeschrieben und dann geprüft; Unternehmer geben ihre eigenen direkt frei
        "festschreiben": eigene and st == "entwurf" and not in_abrechnung and mitarbeiter_reise,
        "freigeben": pruefer and not in_abrechnung and (st == "festgeschrieben" or (u and st == "entwurf")),
        "stornieren": not in_abrechnung and not z["erstattet_am"] and (
            (st == "festgeschrieben" and (eigene or pruefer)) or (pruefer and st == "freigegeben")),
        "erstatten": u and st != "storniert" and (st == "freigegeben" or in_abrechnung or not mitarbeiter_reise),
        "loeschen": eigene and st == "entwurf" and not in_abrechnung and not z["festgeschrieben_am"] and not verlauf
        and not z["erstattet_am"],
        "kopieren": eigene,
        "pruefer": pruefer and not eigene,
        "in_abrechnung": in_abrechnung,
    }


def _stand_festhalten(z: dict) -> dict | None:
    """Berechnet die Reise mit allen Regeln und liefert das Ergebnis zum Festschreiben."""
    eintrag = next((x for x in alle_reisen(nutzer=z["nutzer_id"]) if x["id"] == z["id"]), None)
    return eintrag["ergebnis"] if eintrag else None


def _status_setzen(z: dict, neu: str, **felder) -> None:
    con = verbindung()
    werte = dict(felder, status=neu)
    con.execute(f"UPDATE reisen SET {', '.join(k + ' = ?' for k in werte)}, geaendert = ? WHERE id = ?",
                list(werte.values()) + [jetzt(), z["id"]])
    aktion = {"festgeschrieben": "Reise festgeschrieben", "freigegeben": "Reise freigegeben",
              "storniert": "Reise storniert"}[neu]
    protokolliere(aktion, z["nr"], {k: v for k, v in werte.items() if k != "ergebnis_json"})


def _festschreiben(z: dict, freigeben: bool) -> str | None:
    """Entwurf festschreiben (und bei Bedarf gleich freigeben). Liefert eine Fehlermeldung oder None."""
    felder = {}
    if z["status"] == "entwurf":
        erg = _stand_festhalten(z)
        if erg is None:
            return f"Reise {z['nr']} lässt sich nicht berechnen – bitte zuerst die Angaben prüfen."
        felder.update(ergebnis_json=json.dumps(erg, ensure_ascii=False), festgeschrieben_am=jetzt())
    if freigeben:
        felder.update(freigegeben_am=jetzt(), freigegeben_von=ich()["benutzername"])
    _status_setzen(z, "freigegeben" if freigeben else "festgeschrieben", **felder)
    return None


@bp.route("/reise/<int:reise_id>/festschreiben", methods=["POST"])
def reise_festschreiben(reise_id):
    z = _reise_laden(reise_id)
    ziel = _zurueck(request.form.get("zurueck"), url_for("rk.reise", reise_id=reise_id))
    if not _aktionen(z, [])["festschreiben"]:
        flash(f"Reise {z['nr']} kann nicht festgeschrieben werden.", "fehler")
        return redirect(ziel)
    fehler = _festschreiben(z, freigeben=False)
    if fehler:
        flash(fehler, "fehler")
        return redirect(ziel)
    verbindung().commit()
    flash(f"Reise {z['nr']} festgeschrieben. Sie wartet jetzt auf die Freigabe und lässt sich nicht mehr ändern.", "ok")
    return redirect(ziel)


@bp.route("/reise/<int:reise_id>/freigeben", methods=["POST"])
@nur_pruefer
def reise_freigeben(reise_id):
    z = _reise_laden(reise_id)
    ziel = _zurueck(request.form.get("zurueck"), url_for("rk.reise", reise_id=reise_id))
    if not _aktionen(z, [])["freigeben"]:
        flash(f"Reise {z['nr']} kann nicht freigegeben werden.", "fehler")
        return redirect(ziel)
    fehler = _festschreiben(z, freigeben=True)
    if fehler:
        flash(fehler, "fehler")
        return redirect(ziel)
    verbindung().commit()
    flash(f"Reise {z['nr']} zur Erstattung freigegeben.", "ok")
    return redirect(ziel)


@bp.route("/reise/<int:reise_id>/stornieren", methods=["POST"])
def reise_stornieren(reise_id):
    z = _reise_laden(reise_id)
    ziel = _zurueck(request.form.get("zurueck"), url_for("rk.reise", reise_id=reise_id))
    a = _aktionen(z, [])
    if not a["stornieren"]:
        if a["in_abrechnung"]:
            grund = "Sie steckt in einer Abrechnung – storniere zuerst die Abrechnung."
        elif z["erstattet_am"]:
            grund = "Sie ist schon als erstattet vermerkt – nimm zuerst den Vermerk zurück."
        else:
            grund = "Das ist in diesem Status nicht möglich."
        flash(f"Reise {z['nr']} kann nicht storniert werden. {grund}", "fehler")
        return redirect(ziel)
    _status_setzen(z, "storniert", storniert_am=jetzt(), storniert_von=ich()["benutzername"],
                   storno_grund=(request.form.get("grund") or "").strip()[:300] or None)
    verbindung().commit()
    flash(f"Reise {z['nr']} storniert. Sie bleibt im Verlauf; für eine korrigierte Fassung „Kopie erstellen“ nutzen.",
          "ok")
    _warnung_verrechnete_reisen(z, "Storno")
    return redirect(ziel)


def _naechte_als_haken(zeile: dict) -> str:
    """Reisen aus Version 1.8 und älter speichern nur die Anzahl pauschaler Nächte. Für das Formular
    werden daraus Haken an den ersten Nächten (so hat die alte Version auch gerechnet)."""
    try:
        tage = json.loads(zeile.get("tage_json") or "{}")
    except json.JSONDecodeError:
        tage = {}
    anzahl = int(zeile.get("naechte_pauschal") or 0)
    if not anzahl or any("u" in (v or {}) for v in tage.values()):
        return zeile.get("tage_json") or "{}"
    beginn = datetime.fromisoformat(zeile["beginn"]).date()
    ende = datetime.fromisoformat(zeile["ende"]).date()
    for i in range(min(anzahl, (ende - beginn).days)):
        tag = (beginn + timedelta(days=i)).isoformat()
        tage[tag] = dict(tage.get(tag) or {}, u=True)
    return json.dumps(tage, ensure_ascii=False)


def _verlauf(reise_id: int) -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT a.* FROM reise_abrechnung ra JOIN abrechnungen a ON a.id = ra.abrechnung_id "
        "WHERE ra.reise_id = ? ORDER BY a.erstellt", (reise_id,))]


@bp.route("/reise/<int:reise_id>/erstattet", methods=["POST"])
@nur_unternehmer
def reise_erstattet(reise_id):
    con = verbindung()
    z = _reise_laden(reise_id)
    if not _aktionen(z, [])["erstatten"]:
        flash(f"Reise {z['nr']}: Eine Erstattung lässt sich erst nach der Freigabe vermerken.", "fehler")
        return redirect(_zurueck(request.form.get("zurueck"), url_for("rk.reise", reise_id=reise_id)))
    erstattet = request.form.get("erstattet") == "1"
    wert = date.today().isoformat() if erstattet else None
    con.execute("UPDATE reisen SET erstattet_am = ? WHERE id = ?", (wert, reise_id))
    protokolliere("Erstattung vermerkt" if erstattet else "Erstattung zurückgenommen", z["nr"], {"erstattet_am": wert})
    con.commit()
    anker = (request.form.get("zurueck") or "").partition("#")[2]
    return redirect(_zurueck(request.form.get("zurueck"), url_for("rk.reise", reise_id=reise_id))
                    + (f"#{anker}" if anker else ""))


@bp.route("/reise/<int:reise_id>/loeschen", methods=["POST"])
def reise_loeschen(reise_id):
    con = verbindung()
    z = _reise_laden(reise_id)
    if not _aktionen(z, _verlauf(reise_id))["loeschen"]:
        if z["erstattet_am"] and z["status"] == "entwurf":
            flash("Diese Reise ist als erstattet vermerkt. Nimm zuerst den Vermerk zurück, dann kannst du sie löschen.",
                  "fehler")
        else:
            flash("Diese Reise war schon festgeschrieben und bleibt deshalb erhalten. "
                  "Du kannst sie stornieren und eine Kopie zum Korrigieren erstellen.", "fehler")
        return redirect(url_for("rk.reise", reise_id=reise_id))
    con.execute("DELETE FROM reisen WHERE id = ?", (reise_id,))
    # Entwürfe von Bewirtungsbelegen lösen sich von der Reise; festgeschriebene behalten den Verweis
    con.execute("UPDATE bewirtungen SET reise_id = NULL WHERE reise_id = ? AND status = 'entwurf'", (reise_id,))
    protokolliere("Reise gelöscht", z["nr"], dict(z))
    con.commit()
    flash(f"Reise {z['nr']} gelöscht.", "ok")
    _warnung_verrechnete_reisen(z, "gelöscht")
    return redirect(url_for("rk.uebersicht", jahr=z["ende"][:4], wer=_ansicht_fuer(z["nutzer_id"])))


def _mit_dieser_verrechnet(z: dict) -> list[dict]:
    """Festgeschriebene Reisen derselben Person, deren gespeichertes Ergebnis mit dieser Reise verrechnet ist."""
    treffer = []
    for r in verbindung().execute("SELECT * FROM reisen WHERE nutzer_id = ? AND id != ? AND status != 'storniert' "
                                  "AND ergebnis_json IS NOT NULL ORDER BY beginn", (z["nutzer_id"], z["id"])):
        try:
            tage = json.loads(r["ergebnis_json"]).get("tage", [])
        except (ValueError, AttributeError):
            continue
        if any(m.get("id") == z["id"] for t in tage for m in (t.get("verrechnet") or {}).get("mit", [])):
            treffer.append(dict(r))
    return treffer


def _warnung_verrechnete_reisen(z: dict, was: str) -> None:
    """Review B5: Wird eine Reise storniert oder gelöscht, stimmt das Ergebnis festgeschriebener Reisen nicht mehr,
    die mit ihr verrechnet sind (Wechseltag, zusammengerechnete Stunden, Mahlzeiten) – sofort darauf hinweisen."""
    abhaengig = _mit_dieser_verrechnet(z)
    if not abhaengig:
        return
    nrs = ", ".join(r["nr"] for r in abhaengig)
    mehrere = len(abhaengig) > 1
    text = (f"Achtung: {nrs} {'sind' if mehrere else 'ist'} am selben Tag mit {z['nr']} verrechnet und schon "
            f"festgeschrieben. Ohne {z['nr']} stimmt das Ergebnis dort nicht mehr. Erfasst du {z['nr']} nicht "
            f"korrigiert neu (Kopie), storniere {nrs} und erfasse sie als Kopie neu.")
    abgerechnet = [r["nr"] for r in abhaengig if r["abrechnung_id"]]
    if abgerechnet:
        text += (f" {', '.join(abgerechnet)} {'sind' if len(abgerechnet) > 1 else 'ist'} schon abgerechnet – "
                 "dafür zuerst die Abrechnung stornieren.")
    flash(text, "warn")
    protokolliere(f"Hinweis: verrechnete Reisen nach {was}", z["nr"], {"betroffen": [r["nr"] for r in abhaengig]})
    verbindung().commit()


_VERRECHNET_TEXT = {
    "gleicher_tag": ("Pauschale schon bei ", " berücksichtigt – bei mehreren Reisen am selben Tag gibt es sie nur einmal."),
    "zusammen": ("Mit ", " zusammengerechnet ({stunden}) – die Pauschale wird hier angesetzt."),
    "wechsel": ("An diesem Tag endet bzw. beginnt auch ", " – dort ist der höhere Pauschbetrag schon angesetzt."),
    "differenz": ("An diesem Tag endet bzw. beginnt auch ", " – hier wird nur die Differenz zum Pauschbetrag dort angesetzt."),
    "mahlzeiten": ("Mahlzeiten aus ", " sind hier mitgekürzt – je Tag gibt es nur eine Pauschale."),
}


def _verrechnet_liste(erg: dict | None) -> list[dict]:
    """Tage, die mit einer anderen Reise derselben Person verrechnet wurden – für die Ergebnis-Spalte.
    Die andere Reise wird verlinkt, wenn die angemeldete Person sie öffnen darf."""
    tage = [t for t in ((erg or {}).get("tage") or []) if t.get("verrechnet")]
    if not tage:
        return []
    con = verbindung()
    links = {}
    for i in {m["id"] for t in tage for m in t["verrechnet"]["mit"]}:
        z = con.execute("SELECT * FROM reisen WHERE id = ?", (i,)).fetchone()
        links[i] = url_for("rk.reise", reise_id=i) if z is not None and darf_reise(dict(z)) else None
    liste = []
    for t in tage:
        v = t["verrechnet"]
        vor, nach = _VERRECHNET_TEXT.get(v["art"], _VERRECHNET_TEXT["gleicher_tag"])
        liste.append({"vor": f"{datum(t['datum'])[:-4]}: {vor}",
                      "mit": [{"nr": m["nr"], "url": links.get(m["id"])} for m in v["mit"]],
                      "nach": nach.replace("{stunden}", stunden(v.get("stunden", 0)))})
    return liste


def _kuerzung_text(t: dict) -> str:
    """Spalte „Kürzung“: Betrag, oder bei welcher Reise die Mahlzeit dieses Tages abgezogen wird."""
    if t["kuerzung"]:
        return euro(-t["kuerzung"])
    return f"bei {t['kuerzung_bei']}" if t.get("kuerzung_bei") else "–"


def _tag_json(t: dict) -> dict:
    return {
        "datum": t["datum"], "datum_text": datum(t["datum"], True), "datum_kurz": datum(t["datum"], True)[:-4],
        "art": t["art"], "art_text": ART_TEXT[t["art"]],
        "stunden": stunden(t["stunden"]), "land": t["land"], "land_gewaehlt": t.get("land_gewaehlt", t["land"]),
        "brutto": euro(t["brutto"]), "kuerzung": _kuerzung_text(t),
        "betrag": euro(t["betrag"]), "betrag_cent": t["betrag"], "voll": euro(t["voll"]), "f": t["f"], "m": t["m"],
        "a": t["a"], "hinweise": t["hinweise"], "u": t.get("u", False), "nacht_moeglich": t.get("nacht_moeglich", False),
        "nacht_satz": euro(t.get("nacht_satz", 0)),
        "zuzahlung": {k: euro(v) for k, v in (t.get("zuzahlung") or {}).items()},
    }


@bp.route("/api/berechnen", methods=["POST"])
def api_berechnen():
    daten, fehler = _formular_daten(request.form)
    fehler = [f for f in fehler if "Reiseziel" not in f and "Anlass" not in f]
    if fehler:
        return jsonify({"ok": False, "fehler": fehler})
    reise_id = request.form.get("id", type=int)
    gespeichert = None
    if reise_id:
        z = verbindung().execute("SELECT nutzer_id FROM reisen WHERE id = ?", (reise_id,)).fetchone()
        if z is None or not darf(z["nutzer_id"]):
            reise_id = None
        else:
            gespeichert = z["nutzer_id"]
    reisender = _reisender_waehlen(request.form.get("nutzer_id", type=int), gespeichert or ich()["id"])
    daten["nutzer_id"] = reisender["id"]
    try:
        eintraege = alle_reisen(zusatz=daten, ohne_id=reise_id, nutzer=reisender["id"])
    except ValueError as err:
        return jsonify({"ok": False, "fehler": [str(err)]})
    erg = next(x for x in eintraege if x["id"] == 10**9)["ergebnis"]
    s = erg["summen"]
    # Länderauswahl des Jahres, in dem die Reise beginnt: Das BMF benennt Länder um und führt Städte nicht jedes Jahr
    # eigens. reise.js tauscht die Auswahl aus, wenn sie sich mit dem Datum ändert, und stellt das Land auf den
    # Eintrag, der dort gilt („Tschechien“ ↔ „Tschechische Republik“).
    p = lade_pauschalen()
    tab_jahr = p.auswahl_jahr(_reisejahr(daten["beginn"]))
    return jsonify({
        "ok": True,
        "laender": p.laender(tab_jahr),
        "auswahl_jahr": tab_jahr,
        "land": p.schluessel_im_jahr(tab_jahr, daten["land"]) or daten["land"],
        "tage": [_tag_json(t) for t in erg["tage"]],
        "summen": {k: euro(v) for k, v in s.items() if k not in ("tage_teil", "tage_voll")},
        "gesamt_cent": s["gesamt"],
        "dauer": stunden(erg["dauer_h"]),
        "anzahl_tage": erg["anzahl_tage"],
        "warnungen": erg["warnungen"],
        "verrechnet": _verrechnet_liste(erg),
        "grenzfaelle": [x["text"] for x in erg.get("grenzfaelle", [])],
        "rueckfrage": _grenzfall_rueckfrage(),
    })


def _reisejahr(beginn) -> int | None:
    """Jahr aus dem Beginn einer Reise („2026-12-30T07:00“); None, wenn dort (noch) kein Datum steht."""
    text = str(beginn or "")[:4]
    return int(text) if len(text) == 4 and text.isdigit() and 2000 <= int(text) <= 2100 else None


def _frueheres_land(ziel: str, ohne_id: int | None = None) -> str | None:
    """Land der letzten Reise an denselben Ort (Schreibweise egal: „Zürich“ = „zurich“) – für Nutzer nur aus den
    eigenen Reisen, wie bei den Eingabehilfen. Stornierte Reisen und die gerade bearbeitete zählen nicht."""
    gesucht = orte.vereinfachen(ziel)
    if not gesucht:
        return None
    filter_, werte = ("", []) if ist_unternehmer() else (" AND nutzer_id = ?", [ich()["id"]])
    if ohne_id:
        filter_ += " AND id != ?"
        werte.append(ohne_id)
    for z in verbindung().execute(
            f"SELECT ziel, land FROM reisen WHERE ziel != '' AND status != 'storniert'{filter_} "
            "ORDER BY id DESC LIMIT 500", werte):
        if orte.vereinfachen(z[0]) == gesucht:
            return z[1]
    return None


@bp.route("/api/ort")
def api_ort():
    """Passt das gewählte Land zum Reiseziel? Antwort für den Hinweis unter der Länderauswahl (siehe rk/orte.py).
    Nur ein Vorschlag – gerechnet wird mit dem Land, das im Formular steht."""
    ziel = _einzeilig(request.args.get("ort", ""))[:ZIEL_MAX]
    land = _einzeilig(request.args.get("land", ""))[:ZIEL_MAX]
    p = lade_pauschalen()
    jahr = _reisejahr(request.args.get("jahr"))
    auswahl = orte.aufbau(p, jahr)  # Auswahl wie im Formular: Jahr des Reisebeginns
    # Ein gespeicherter Eintrag aus der Tabelle eines anderen Jahres („Tschechische Republik“, Paris) zählt als der
    # Eintrag, mit dem in diesem Jahr gerechnet wird – sonst käme eine Rückfrage zum selben Land
    land = p.schluessel_im_jahr(p.auswahl_jahr(jahr), land) or land
    frueher = orte.in_auswahl(_frueheres_land(ziel, request.args.get("id", type=int)), p, auswahl)
    return jsonify(orte.pruefen(ziel, land, auswahl, frueher))


def _grenzfall_rueckfrage() -> str:
    """Wen soll man bei einem Grenzfall fragen? Mitarbeiter ihren Vorgesetzten, Unternehmer den Steuerberater."""
    if ist_unternehmer():
        return "Bitte stimm die Abrechnung dieser Reise mit deinem Steuerberater ab."
    return "Bitte sprich die Abrechnung dieser Reise mit deinem Vorgesetzten ab, bevor du sie festschreibst."


# ---------------------------------------------------------------- Abrechnung
def _reisender_aus_anfrage(quelle) -> dict:
    """Für wen wird abgerechnet? Nutzer immer für sich, Unternehmer für jede Person.
    Ohne Angabe gilt die zuletzt gewählte Person (auch aus der Reiseübersicht)."""
    personen = alle_nutzer()
    me = ich()
    if not ist_unternehmer():
        return personen[me["id"]]
    wunsch = quelle.get("fuer", type=int)
    if wunsch in personen:
        session["wer"] = "ich" if wunsch == me["id"] else str(wunsch)
        return personen[wunsch]
    gemerkt = session.get("wer", "ich")
    if gemerkt.isdigit() and int(gemerkt) in personen:
        return personen[int(gemerkt)]
    return personen[me["id"]]


def _zeitraum_oder_zurueck(quelle, nutzer_id: int) -> tuple[date, date]:
    """Wie `_zeitraum_aus_anfrage`; ein ungültiger Zeitraum führt mit Meldung zurück zur Abrechnung statt zu einem
    Serverfehler."""
    try:
        return _zeitraum_aus_anfrage(quelle, nutzer_id)
    except ValueError:
        flash("Der Zeitraum ist ungültig.", "fehler")
        abort(redirect(url_for("rk.abrechnung")))


def _zeitraum_aus_anfrage(quelle, nutzer_id: int) -> tuple[date, date]:
    monat = quelle.get("monat")
    von, bis = quelle.get("von"), quelle.get("bis")
    if von or bis:  # ValueError bei ungültigen Angaben – die Aufrufer melden „Der Zeitraum ist ungültig.“
        von, bis = datum_streng(von), datum_streng(bis)
        if von > bis:
            raise ValueError("Der Zeitraum endet vor seinem Beginn.")
        return von, bis
    if monat:
        j, m = monat_streng(monat)
    else:  # Monat der ältesten Reise, die noch in keiner Abrechnung ist
        offene = [x for x in alle_reisen(nutzer=nutzer_id) if not x["daten"].get("abrechnung_id")]
        if offene:
            ende = min(x["daten"]["ende"] for x in offene)
            j, m = int(ende[:4]), int(ende[5:7])
        else:
            heute = date.today()
            j, m = heute.year, heute.month
    von = date(j, m, 1)
    bis = date(j + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return von, bis


def _im_zeitraum(x: dict, von: date, bis: date) -> bool:
    return von <= datetime.fromisoformat(x["daten"]["ende"]).date() <= bis


def _stand_je_person(von: date, bis: date) -> dict[int, dict]:
    """Für die Personenauswahl: wie viele Reisen warten auf Freigabe bzw. sind abrechenbar?"""
    personen = alle_nutzer()
    stand: dict[int, dict] = {}
    for x in alle_reisen():
        z = stand.setdefault(x["nutzer_id"], {"freigabe": 0, "abrechenbar": 0})
        if x["status"] == "festgeschrieben":
            z["freigabe"] += 1
        if _im_zeitraum(x, von, bis) and abrechenbar(x, personen.get(x["nutzer_id"])):
            z["abrechenbar"] += 1
    return stand


@bp.route("/abrechnung")
def abrechnung():
    e = einstellungen()
    reisender = _reisender_aus_anfrage(request.args)
    try:
        von, bis = _zeitraum_aus_anfrage(request.args, reisender["id"])
    except ValueError:
        flash("Der Zeitraum ist ungültig.", "fehler")
        return redirect(url_for("rk.abrechnung"))
    con = verbindung()
    alle_der_person = alle_reisen(nutzer=reisender["id"], mit_storniert=True)
    gueltige = [x for x in alle_der_person if x["status"] != "storniert"]
    im_zeitraum = [x for x in alle_der_person if _im_zeitraum(x, von, bis)]
    # Abrechnung (PDF/DATEV): Mitarbeiter-Reisen erst nach der Freigabe, eigene Reisen von Unternehmern direkt
    reisen = [x for x in im_zeitraum if abrechenbar(x, reisender)]
    fehlerhaft = [x for x in im_zeitraum if x["ergebnis"] is None and x["status"] != "storniert"]
    nicht_freigegeben = [x for x in im_zeitraum if not x["daten"].get("abrechnung_id")
                         and x["status"] in ("entwurf", "festgeschrieben") and x not in reisen]
    zur_freigabe = [x for x in gueltige if x["status"] == "festgeschrieben"]
    entwuerfe = [x for x in im_zeitraum if x["status"] == "entwurf" and _aktionen(x["daten"], [])["festschreiben"]]
    posten = buchungen(reisen, e, "RKA-Vorschau", bis, reisender)
    summe = sum(x["ergebnis"]["summen"]["gesamt"] for x in reisen)
    probleme = datev.pruefe(e, von, bis, konten_fuer(reisender, e), posten) if ist_unternehmer() else []
    sperren = datev.sperrgruende(e, von, bis)
    if ist_unternehmer():
        bisher = [dict(z) for z in con.execute("SELECT * FROM abrechnungen ORDER BY erstellt DESC")]
    else:
        bisher = [dict(z) for z in con.execute("SELECT * FROM abrechnungen WHERE nutzer_id = ? ORDER BY erstellt DESC",
                                               (ich()["id"],))]
    namen = {i: anzeigename(n) for i, n in alle_nutzer().items()}
    # Erstattung vom Firmenkonto: Stand je Abrechnung und Summe offener Beträge der Person
    erstattung = {z[0]: {"reisen": z[1], "erstattet": z[2], "am": z[3]} for z in con.execute(
        "SELECT abrechnung_id, COUNT(*), SUM(erstattet_am IS NOT NULL), MAX(erstattet_am) FROM reisen "
        "WHERE abrechnung_id IS NOT NULL GROUP BY abrechnung_id")}
    noch_offen = {"betrag": 0, "reisen": 0}
    for x in gueltige:
        betrag = (x["ergebnis"] or {}).get("summen", {}).get("gesamt", 0)
        if betrag and not x["daten"].get("erstattet_am"):
            noch_offen["betrag"] += betrag
            noch_offen["reisen"] += 1
    personen = []
    if ist_unternehmer() and len(namen) > 1:
        stand = _stand_je_person(von, bis)
        personen = [dict(n, anzeige=anzeigename(n), **stand.get(i, {"freigabe": 0, "abrechenbar": 0}))
                    for i, n in alle_nutzer().items() if n["aktiv"] or i in stand or i == reisender["id"]]
    frei = request.args.get("von") is not None
    fuer = reisender["id"] if ist_unternehmer() else None
    aktionen = {x["id"]: _aktionen(x["daten"], []) for x in im_zeitraum + zur_freigabe}
    return render_template("abrechnung.html", von=von, bis=bis, zeitraum=zeitraum_text(von, bis), reisen=reisen,
                           posten=posten, summe=summe, probleme=probleme, sperren=sperren, bisher=bisher, e=e,
                           fehlerhaft=fehlerhaft, frei=frei, monat=f"{von:%Y-%m}", reisender=reisender,
                           reisender_name=anzeigename(reisender), fuer=fuer, personen=personen, namen=namen,
                           erstattung=erstattung, noch_offen=noch_offen, hier=request.full_path,
                           ohne_name=not (reisender.get("name") or "").strip(), im_zeitraum=im_zeitraum,
                           zur_freigabe=zur_freigabe, entwuerfe=entwuerfe, nicht_freigegeben=nicht_freigegeben,
                           aktionen=aktionen, mitarbeiter_person=ist_mitarbeiter(reisender),
                           bw_offen=_bw_offen([x["daten"] for x in im_zeitraum + zur_freigabe
                                               if x["status"] != "storniert"]),
                           ort_vorschlag=_ort_vorschlag(reisender["id"], e) if ist_unternehmer() else "",
                           heute=date.today().isoformat(),
                           hat_unterschrift=unterschrift.hochgeladen_am(reisender["id"]) is not None,
                           hat_unterschrift_ich=unterschrift.hochgeladen_am(ich()["id"]) is not None)


@bp.route("/abrechnung/festschreiben", methods=["POST"])
def abrechnung_festschreiben():
    """Alle Entwürfe der Person im Zeitraum festschreiben (Mitarbeiter: „zur Freigabe einreichen“)."""
    reisender = _reisender_aus_anfrage(request.form)
    von, bis = _zeitraum_oder_zurueck(request.form, reisender["id"])
    con = schreibsperre()  # Stand lesen und festschreiben ohne Änderung dazwischen
    erledigt, fehler = [], []
    for x in alle_reisen(nutzer=reisender["id"]):
        if x["status"] == "entwurf" and _im_zeitraum(x, von, bis):
            z = dict(con.execute("SELECT * FROM reisen WHERE id = ?", (x["id"],)).fetchone())
            if not _aktionen(z, [])["festschreiben"]:
                continue
            meldung = _festschreiben(z, freigeben=False)
            (fehler.append(meldung) if meldung else erledigt.append(z["nr"]))
    con.commit()
    for meldung in fehler:
        flash(meldung, "fehler")
    if erledigt:
        flash(f"{len(erledigt)} {'Reise' if len(erledigt) == 1 else 'Reisen'} festgeschrieben "
              f"({', '.join(erledigt)}). Sie warten jetzt auf die Freigabe.", "ok")
    return redirect(url_for("rk.abrechnung", von=von.isoformat(), bis=bis.isoformat(), fuer=reisender["id"]
                            if ist_unternehmer() else None))


@bp.route("/abrechnung/freigeben", methods=["POST"])
@nur_pruefer
def abrechnung_alle_freigeben():
    """Alle festgeschriebenen Reisen einer Person zur Erstattung freigeben."""
    reisender = alle_nutzer().get(request.form.get("fuer", type=int))
    if reisender is None:
        abort(404)
    con = schreibsperre()  # Stand lesen und freigeben ohne Änderung dazwischen
    erledigt = []
    for z in con.execute("SELECT * FROM reisen WHERE nutzer_id = ? AND status = 'festgeschrieben' "
                         "AND abrechnung_id IS NULL ORDER BY beginn", (reisender["id"],)).fetchall():
        z = dict(z)
        if _aktionen(z, [])["freigeben"] and not _festschreiben(z, freigeben=True):
            erledigt.append(z["nr"])
    con.commit()
    if erledigt:
        flash(f"{len(erledigt)} {'Reise' if len(erledigt) == 1 else 'Reisen'} von {anzeigename(reisender)} "
              f"zur Erstattung freigegeben ({', '.join(erledigt)}).", "ok")
    return redirect(_zurueck(request.form.get("zurueck"), url_for("rk.abrechnung", fuer=reisender["id"])))


@bp.route("/freigabe")
@nicht_auf_einem_pc
@nur_pruefer
def freigabe():
    """Arbeitsliste für Unternehmer und Assistenz: alle festgeschriebenen Reisen der Mitarbeiter,
    nach Person gruppiert, dazu die zuletzt getroffenen Entscheidungen."""
    personen = alle_nutzer()
    offen = {z["id"] for z in _offene_freigaben()}
    mitarbeiter = [i for i, n in personen.items() if ist_mitarbeiter(n)]
    eintraege = alle_reisen(nutzer=mitarbeiter, mit_storniert=True) if mitarbeiter else []
    gruppen: dict[int, dict] = {}
    for x in sorted(eintraege, key=lambda x: x["daten"]["beginn"]):
        if x["id"] in offen:
            g_ = gruppen.setdefault(x["nutzer_id"], {"person": personen[x["nutzer_id"]], "reisen": [], "summe": 0})
            g_["reisen"].append(x)
            g_["summe"] += (x["ergebnis"] or {}).get("summen", {}).get("gesamt", 0)
    gruppen_liste = sorted(gruppen.values(), key=lambda g_: anzeigename(g_["person"]).lower())
    # Zuletzt entschieden: Freigaben und Stornos durch Prüfer (nicht die eigenen Stornos der Reisenden)
    entschieden = []
    for x in eintraege:
        d = x["daten"]
        if not (ist_unternehmer() or prueft_fuer(d)):
            continue
        besitzer = personen[x["nutzer_id"]]["benutzername"].lower()
        if x["status"] == "storniert" and d["storniert_von"] and d["storniert_von"].lower() != besitzer:
            entschieden.append((d["storniert_am"], d["storniert_von"], x))
        elif x["status"] == "freigegeben" and d["freigegeben_von"]:
            entschieden.append((d["freigegeben_am"], d["freigegeben_von"], x))
    entschieden.sort(key=lambda t: t[0] or "", reverse=True)
    eigene_wartend = sum(1 for x in alle_reisen(nutzer=ich()["id"]) if x["status"] == "festgeschrieben") \
        if ist_assistenz() else 0
    namen = {i: anzeigename(n) for i, n in personen.items()}
    bewirtungen = [_bw_listeneintrag(z) for z in _offene_bewirtungen()]
    bw_offen = _bw_offen([x["daten"] for g_ in gruppen_liste for x in g_["reisen"]])
    return render_template("freigabe.html", gruppen=gruppen_liste, entschieden=entschieden[:12], namen=namen,
                           anzahl=len(offen), eigene_wartend=eigene_wartend, hier=request.full_path,
                           bewirtungen=bewirtungen, bw_offen=bw_offen)


ORT_MAX = 60


def _ort_vorschlag(reisender_id: int, e: dict) -> str:
    """Vorschlag für „Ort“: zuletzt benutzter Ort bei dieser Person, sonst der Ort der Firma."""
    zeile = verbindung().execute("SELECT ort FROM abrechnungen WHERE nutzer_id = ? AND COALESCE(ort, '') != '' "
                                 "ORDER BY erstellt DESC, id DESC LIMIT 1", (reisender_id,)).fetchone()
    return zeile[0] if zeile else (e.get("firma_ort") or "").strip()


def _ort_datum_aus_anfrage(quelle, reisen: list[dict], reisender: dict, art: str) -> dict:
    """Ort, Datum und Unterschriften für das PDF aus dem Formular „Abrechnung erstellen“.

    Alles ist freiwillig; leere Felder bleiben auf dem PDF zum Ausfüllen von Hand frei.
    Wirft ValueError mit einem verständlichen Text."""
    ort = _einzeilig(quelle.get("ort", ""))[:ORT_MAX]
    text = (quelle.get("datum") or "").strip()
    tag = None
    if text:
        try:
            tag = datum_streng(text)
        except ValueError:
            raise ValueError("Das Datum für die Unterschrift ist ungültig.") from None
        letzte = max((datetime.fromisoformat(x["daten"]["ende"]).date() for x in reisen), default=None)
        if letzte and tag < letzte:
            raise ValueError(f"Das Datum für die Unterschrift liegt vor dem Ende der letzten Reise ({letzte:%d.%m.%Y}).")
        if tag > date.today() + timedelta(days=1):
            raise ValueError("Das Datum für die Unterschrift liegt in der Zukunft.")
    bild = unterschrift.laden(reisender["id"]) if quelle.get("unterschrift") else None
    bild_ag = unterschrift.laden(ich()["id"]) if art == "mitarbeiter" and quelle.get("unterschrift_ag") else None
    return {"ort": ort, "datum": tag, "bild": bild, "bild_ag": bild_ag,
            "ort_datum": ", ".join(x for x in (ort, f"{tag:%d.%m.%Y}" if tag else "") if x),
            "vermerk": {"reisende": bild is not None, "arbeitgeber": ich()["benutzername"] if bild_ag else None}}


@bp.route("/abrechnung/vorschau.pdf")
def abrechnung_vorschau():
    e = einstellungen()
    reisender = _reisender_aus_anfrage(request.args)
    von, bis = _zeitraum_oder_zurueck(request.args, reisender["id"])
    reisen = [x for x in reisen_im_zeitraum(von, bis, reisender["id"]) if x["ergebnis"] is not None
              and (abrechenbar(x, reisender) or not ist_unternehmer())]
    if not reisen:
        flash("Im gewählten Zeitraum gibt es keine Reisen für eine Abrechnung.", "fehler")
        return redirect(url_for("rk.abrechnung", monat=f"{von:%Y-%m}"))
    art = abrechnungsart(reisender, e)
    zusatz = {}
    if ist_unternehmer():  # Ort, Datum und Unterschriften setzt nur, wer die Abrechnung erstellt
        try:
            zusatz = _ort_datum_aus_anfrage(request.args, reisen, reisender, art)
        except ValueError as err:
            flash(str(err), "fehler")
            return redirect(url_for("rk.abrechnung", von=von.isoformat(), bis=bis.isoformat(), fuer=reisender["id"]))
    nr = "Vorschau"
    daten = pdf.erzeuge(reisen=reisen, posten=buchungen(reisen, e, nr, bis, reisender), e=e, nr=nr,
                        zeitraum_text=zeitraum_text(von, bis), vorschau=True, logo=marke.logo_pfad("pdf", e),
                        reisender=(reisender.get("name") or "").strip(), art=art,
                        ort_datum=zusatz.get("ort_datum", ""), unterschrift=zusatz.get("bild"),
                        unterschrift_ag=zusatz.get("bild_ag"))
    return Response(daten, mimetype="application/pdf",
                    headers={"Content-Disposition": "inline; filename=Vorschau_Reisekosten.pdf"})


def _posten_json(posten: list[dict]) -> str:
    return json.dumps([dict(p, datum=p["datum"].isoformat()) for p in posten], ensure_ascii=False)


def _posten_aus_json(text: str) -> list[dict]:
    return [dict(p, datum=date.fromisoformat(p["datum"])) for p in json.loads(text)]


def _neue_dateien(ordner: Path, dateien: dict) -> list:
    """Schreibt die Dateien einer neuen Abrechnung, ohne je eine vorhandene zu überschreiben (eine erstellte
    Abrechnung bleibt, wie sie ist). Liegt unter dem Namen schon eine Datei, gehört sie zu keiner Abrechnung – die
    Nummer ist ja noch frei, es ist der Rest eines abgebrochenen Versuchs. Sie wird umbenannt, nicht gelöscht.
    Klappt das Schreiben nicht, werden die schon geschriebenen Dateien dieses Versuchs wieder entfernt."""
    geschrieben = []
    try:
        for name, daten in dateien.items():
            ziel = ordner / name
            if ziel.exists():
                rest = ziel.with_name(f"{ziel.stem}_unbenutzt_{datetime.now():%Y%m%d-%H%M%S}{ziel.suffix}")
                os.replace(ziel, rest)
                current_app.logger.warning("Datei ohne Abrechnung gefunden und umbenannt: %s -> %s", name, rest.name)
            with open(ziel, "xb") as f:
                geschrieben.append(ziel)
                f.write(daten)
    except BaseException:
        for datei in geschrieben:
            datei.unlink(missing_ok=True)
        raise
    return geschrieben


@bp.route("/abrechnung/erstellen", methods=["POST"])
@nur_unternehmer
def abrechnung_erstellen():
    e = einstellungen()
    reisender = _reisender_aus_anfrage(request.form)
    von, bis = _zeitraum_oder_zurueck(request.form, reisender["id"])
    fuer = reisender["id"] if ist_unternehmer() else None
    zurueck = url_for("rk.abrechnung", von=von.isoformat(), bis=bis.isoformat(), fuer=fuer)
    name = (reisender.get("name") or "").strip()
    if not name:
        flash("Für die Abrechnung fehlt der Name der reisenden Person. "
              + ("Trag ihn unter „Benutzer“ ein." if reisender["id"] != ich()["id"] else "Trag ihn in deinem Profil ein."),
              "fehler")
        return redirect(zurueck)
    # Ab hier ist die Datenbank für andere Schreiber gesperrt (bis zum commit): Klickt jemand doppelt oder rechnen
    # zwei gleichzeitig ab, sieht die zweite Anfrage die Reisen schon abgerechnet und bekommt eine eigene Nummer.
    con = schreibsperre()
    reisen = [x for x in reisen_im_zeitraum(von, bis, reisender["id"]) if abrechenbar(x, reisender)]
    if not reisen:
        flash("Im gewählten Zeitraum gibt es keine Reisen, die abgerechnet werden können"
              + (" – Reisen von Mitarbeitern müssen zuerst freigegeben werden." if ist_mitarbeiter(reisender) else "."),
              "fehler")
        return redirect(zurueck)
    art = abrechnungsart(reisender, e)
    try:
        zusatz = _ort_datum_aus_anfrage(request.form, reisen, reisender, art)
    except ValueError as err:
        flash(f"{err} Die Abrechnung wurde nicht erstellt.", "fehler")
        return redirect(zurueck)
    sperren = datev.sperrgruende(e, von, bis)
    if sperren:  # der DATEV-Buchungsstapel wäre ungültig (z. B. zwei Wirtschaftsjahre)
        for text in sperren:
            flash(text, "fehler")
        flash("Die Abrechnung wurde nicht erstellt.", "fehler")
        return redirect(zurueck)
    nr = naechste_abrechnungsnr(bis.year)
    posten = buchungen(reisen, e, nr, bis, reisender)
    text = zeitraum_text(von, bis)
    pdf_daten = pdf.erzeuge(reisen=reisen, posten=posten, e=e, nr=nr, zeitraum_text=text,
                            logo=marke.logo_pfad("pdf", e), reisender=name, art=art,
                            ort_datum=zusatz["ort_datum"], unterschrift=zusatz["bild"],
                            unterschrift_ag=zusatz["bild_ag"])
    csv_daten = datev.erzeuge(posten, e, von, bis, f"Reisekosten {nr}")
    pdf_name = f"{nr}_Reisekostenabrechnung.pdf"
    csv_name = f"EXTF_Buchungsstapel_{nr}.csv"
    summe = sum(x["ergebnis"]["summen"]["gesamt"] for x in reisen)
    cur = con.execute(
        "INSERT INTO abrechnungen (nr, von, bis, erstellt, summe, anzahl, pdf, csv, nutzer_id, posten_json, art,"
        " ort, unterschrieben_am, unterschrift_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (nr, von.isoformat(), bis.isoformat(), jetzt(), summe, len(reisen), pdf_name, csv_name, reisender["id"],
         _posten_json(posten), art, zusatz["ort"] or None, zusatz["datum"].isoformat() if zusatz["datum"] else None,
         json.dumps(zusatz["vermerk"], ensure_ascii=False)),
    )
    abr_id = cur.lastrowid
    for x in reisen:
        # Eigene Reisen von Unternehmern werden damit zugleich festgeschrieben und freigegeben
        con.execute("UPDATE reisen SET abrechnung_id = ?, ergebnis_json = ?, status = 'freigegeben', "
                    "festgeschrieben_am = COALESCE(festgeschrieben_am, ?), freigegeben_am = COALESCE(freigegeben_am, ?), "
                    "freigegeben_von = COALESCE(freigegeben_von, ?) WHERE id = ?",
                    (abr_id, json.dumps(x["ergebnis"], ensure_ascii=False), jetzt(), jetzt(), ich()["benutzername"],
                     x["id"]))
        con.execute("INSERT OR IGNORE INTO reise_abrechnung (reise_id, abrechnung_id) VALUES (?, ?)", (x["id"], abr_id))
    protokolliere("Abrechnung erstellt", nr, {"zeitraum": text, "reisende": reisender["benutzername"],
                                              "reisen": [x["nr"] for x in reisen], "summe": summe,
                                              "ort_datum": zusatz["ort_datum"], "unterschriften": zusatz["vermerk"]})
    # Dateien erst jetzt schreiben, kurz vor dem commit: Scheitert etwas, gibt es weder Dateien noch Abrechnung
    geschrieben = _neue_dateien(datenordner() / "abrechnungen", {pdf_name: pdf_daten, csv_name: csv_daten})
    try:
        con.commit()
    except Exception:
        for datei in geschrieben:
            datei.unlink(missing_ok=True)
        raise
    flash(f"Abrechnung {nr} erstellt: {len(reisen)} {'Reise' if len(reisen) == 1 else 'Reisen'}, {euro(summe)}. "
          "PDF und DATEV-Datei stehen unter „Bisherige Abrechnungen“.", "ok")
    return redirect(url_for("rk.abrechnung", monat=f"{von:%Y-%m}", fuer=fuer) + f"#a-{nr}")


@bp.route("/abrechnung/<int:abr_id>/erstattet", methods=["POST"])
@nur_unternehmer
def abrechnung_erstattet(abr_id):
    """Alle Reisen einer freigegebenen Abrechnung als vom Firmenkonto erstattet vermerken (oder zurücknehmen)."""
    con = schreibsperre()  # ein gleichzeitiger Storno der Abrechnung kommt davor oder danach, nicht dazwischen
    a = con.execute("SELECT * FROM abrechnungen WHERE id = ?", (abr_id,)).fetchone()
    if a is None or a["status"] != "aktiv":
        abort(404)
    erstattet = request.form.get("erstattet") == "1"
    if erstattet:  # schon einzeln vermerkte Reisen behalten ihr Datum
        con.execute("UPDATE reisen SET erstattet_am = ? WHERE abrechnung_id = ? AND erstattet_am IS NULL",
                    (date.today().isoformat(), abr_id))
    else:
        con.execute("UPDATE reisen SET erstattet_am = NULL WHERE abrechnung_id = ?", (abr_id,))
    protokolliere("Erstattung vermerkt" if erstattet else "Erstattung zurückgenommen", a["nr"],
                  {"abrechnung": a["nr"], "erstattet": erstattet})
    con.commit()
    flash(f"{a['nr']}: " + ("als vom Firmenkonto erstattet vermerkt." if erstattet else "Erstattung zurückgenommen."), "ok")
    return redirect(_zurueck(request.form.get("zurueck"), url_for("rk.abrechnung", fuer=a["nutzer_id"])) + f"#a-{a['nr']}")


def _zurueck(ziel: str | None, standard: str) -> str:
    """Nur Rücksprünge innerhalb von PauschPilot zulassen."""
    return sicheres_ziel((ziel or "").split("#")[0], standard)


def _abr_datei(name) -> Path:
    """Vorhandene Datei einer Abrechnung – sonst 404 (auch bei Namen mit Ordnerangaben)."""
    pfad = abrechnungsdatei(name)
    if pfad is None or not pfad.is_file():
        abort(404)
    return pfad


def _storno_pdf(a) -> str | None:
    """Liefert den Dateinamen des PDFs mit STORNIERT-Wasserzeichen (legt es bei Bedarf an)."""
    if a["status"] != "storniert":
        return None
    name = a["pdf_storno"] or f"{a['nr']}_Reisekostenabrechnung_STORNIERT.pdf"
    ziel = abrechnungsdatei(name)
    if ziel is None:
        abort(404)
    if not ziel.exists():
        pdf.stempel_storniert(_abr_datei(a["pdf"]), ziel, datum(a["storniert"] or jetzt()))
        con = verbindung()
        con.execute("UPDATE abrechnungen SET pdf_storno = ? WHERE id = ?", (name, a["id"]))
        con.commit()
    return name


@bp.route("/abrechnung/<int:abr_id>/<art>")
def abrechnung_datei(abr_id, art):
    con = verbindung()
    a = con.execute("SELECT * FROM abrechnungen WHERE id = ?", (abr_id,)).fetchone()
    if a is None or not darf(a["nutzer_id"]):
        abort(404)
    if art not in ("pdf", "original") and not ist_unternehmer():
        abort(403)  # DATEV-Dateien gehen nur an Unternehmer
    storno_pdf = _storno_pdf(a)
    if art == "pdf":
        name = storno_pdf or a["pdf"]
        return send_file(_abr_datei(name), mimetype="application/pdf", download_name=name)
    if art == "original":
        return send_file(_abr_datei(a["pdf"]), mimetype="application/pdf", download_name=a["pdf"])
    if art == "csv":
        return send_file(_abr_datei(a["csv"]), mimetype="text/csv", as_attachment=True, download_name=a["csv"])
    if art == "storno" and a["csv_storno"]:
        return send_file(_abr_datei(a["csv_storno"]), mimetype="text/csv", as_attachment=True,
                         download_name=a["csv_storno"])
    if art == "zip":
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
            if storno_pdf:
                z.write(_abr_datei(storno_pdf), storno_pdf)
                if a["csv_storno"]:
                    z.write(_abr_datei(a["csv_storno"]), a["csv_storno"])
            else:
                z.write(_abr_datei(a["pdf"]), a["pdf"])
                z.write(_abr_datei(a["csv"]), a["csv"])
        puffer.seek(0)
        zusatz = "_STORNO" if storno_pdf else ""
        return send_file(puffer, mimetype="application/zip", as_attachment=True,
                         download_name=f"{a['nr']}{zusatz}_fuer_Steuerberater.zip")
    abort(404)


@bp.route("/abrechnung/<int:abr_id>/stornieren", methods=["POST"])
@nur_unternehmer
def abrechnung_stornieren(abr_id):
    e = einstellungen()
    con = schreibsperre()  # doppelter Klick oder zwei gleichzeitig: der zweite Storno sieht den ersten
    a = con.execute("SELECT * FROM abrechnungen WHERE id = ?", (abr_id,)).fetchone()
    if a is None:
        abort(404)
    if a["status"] != "aktiv":
        flash(f"Abrechnung {a['nr']} ist schon storniert.", "warn")
        return redirect(url_for("rk.abrechnung", von=a["von"], bis=a["bis"], fuer=a["nutzer_id"]))
    zeilen = [dict(z) for z in con.execute("SELECT * FROM reisen WHERE abrechnung_id = ? ORDER BY beginn", (abr_id,))]
    # DATEV-Storno (Generalumkehr) aus dem festgeschriebenen Stand, falls der Steuerberater schon gebucht hat
    csv_storno = None
    von, bis = date.fromisoformat(a["von"]), date.fromisoformat(a["bis"])
    if a["posten_json"]:
        posten = _posten_aus_json(a["posten_json"])  # genau die Buchungen von damals
    else:  # Abrechnungen aus Version 1.6 und älter
        eintraege = [{"daten": z, "ergebnis": json.loads(z["ergebnis_json"])} for z in zeilen if z["ergebnis_json"]]
        posten = buchungen(eintraege, e, a["nr"], bis, alle_nutzer().get(a["nutzer_id"])) if eintraege else []
    if posten:
        csv_storno = f"EXTF_Buchungsstapel_{a['nr']}_STORNO.csv"
        ziel = abrechnungsdatei(csv_storno)
        if ziel is None:
            abort(404)
        ziel.write_bytes(datev.erzeuge(posten, e, von, bis, f"Storno {a['nr']}", storno=True))
    jetzt_text = jetzt()
    con.execute("UPDATE abrechnungen SET status = 'storniert', storniert = ?, csv_storno = ? WHERE id = ?",
                (jetzt_text, csv_storno, abr_id))
    # Wie die Abrechnung damals erstellt wurde, entscheidet – nicht die heutige Rolle der Person (die kann sich
    # geändert haben). Abrechnungen ohne gespeicherte Art (ältere Versionen) richten sich nach der Rolle.
    if a["art"] in ("mitarbeiter", "unternehmer", "geschaeftsfuehrer"):
        mitarbeiter_abrechnung = a["art"] == "mitarbeiter"
    else:
        mitarbeiter_abrechnung = ist_mitarbeiter(alle_nutzer().get(a["nutzer_id"]))
    erstattung_zurueck = []
    for z in zeilen:
        if mitarbeiter_abrechnung:
            # Freigabe bleibt bestehen; die Führungskraft kann einzelne Reisen jetzt stornieren
            con.execute("UPDATE reisen SET abrechnung_id = NULL WHERE id = ?", (z["id"],))
        else:  # eigene Reisen von Unternehmern: wieder bearbeitbar wie vor der Abrechnung, ohne Erstattungsvermerk
            if z["erstattet_am"]:
                erstattung_zurueck.append(z["nr"])
            con.execute("UPDATE reisen SET abrechnung_id = NULL, ergebnis_json = NULL, status = 'entwurf', "
                        "festgeschrieben_am = NULL, freigegeben_am = NULL, freigegeben_von = NULL, erstattet_am = NULL "
                        "WHERE id = ?", (z["id"],))
    protokolliere("Abrechnung storniert", a["nr"], {"reisen": [z["nr"] for z in zeilen],
                                                    "erstattung_zurueckgenommen": erstattung_zurueck})
    con.commit()
    try:
        _storno_pdf(con.execute("SELECT * FROM abrechnungen WHERE id = ?", (abr_id,)).fetchone())
    except Exception as fehler:  # noqa: BLE001 – Storno gilt trotzdem; PDF wird beim Abruf erneut erzeugt
        current_app.logger.warning("Storno-PDF für %s nicht erzeugt: %s", a["nr"], fehler)
    flash(f"Abrechnung {a['nr']} storniert. Sie bleibt mit dem Vermerk STORNIERT im Verlauf. "
          + ("Die Reisen bleiben freigegeben; fehlerhafte kannst du jetzt einzeln stornieren. "
             if mitarbeiter_abrechnung else
             "Die Reisen sind wieder Entwürfe und können korrigiert werden. ")
          + (f"Der Erstattungsvermerk bei {', '.join(erstattung_zurueck)} wurde zurückgenommen – vermerke ihn nach "
             "der neuen Abrechnung wieder. " if erstattung_zurueck else "")
          + "Hatte der Steuerberater sie schon gebucht, gib ihm die DATEV-Storno-Datei.", "ok")
    return redirect(url_for("rk.abrechnung", von=a["von"], bis=a["bis"], fuer=a["nutzer_id"]))


# ---------------------------------------------------------------- Bewirtungsbelege
# Eigenbeleg über eine Bewirtung aus geschäftlichem Anlass (Fachlogik in rk/bewirtung.py). Festschreiben ist die
# elektronische Unterschrift der bewirtenden Person – das kann nur sie selbst. Belege von Mitarbeitern gibt ein
# Unternehmer oder die Assistenz frei (nie die eigenen), Unternehmer geben ihre eigenen mit dem Festschreiben frei.
def prueft_bewirtung_fuer(z: dict) -> bool:
    """Die Assistenz sieht Belege anderer Mitarbeiter ab dem Festschreiben, nie ihre eigenen zur Prüfung."""
    if not ist_assistenz() or z["nutzer_id"] == g.nutzer["id"]:
        return False
    return ist_mitarbeiter(alle_nutzer().get(z["nutzer_id"])) and bool(
        z["festgeschrieben_am"] or z["status"] != "entwurf")


def darf_bewirtung(z: dict) -> bool:
    return darf(z["nutzer_id"]) or prueft_bewirtung_fuer(z)


def _sichtbare_belege(bedingung: str, wert) -> list[dict]:
    """Bewirtungsbelege zu einer Bedingung (Kopien, Original), aber nur die, die man sehen darf."""
    return [dict(z) for z in verbindung().execute(f"SELECT * FROM bewirtungen WHERE {bedingung}", (wert,))
            if darf_bewirtung(dict(z))]


def _bewirtung_laden(bw_id: int) -> dict:
    z = _sperre_bei_aenderung().execute("SELECT * FROM bewirtungen WHERE id = ?", (bw_id,)).fetchone()
    if z is None or not darf_bewirtung(dict(z)):
        abort(404)
    return dict(z)


def _bw_aktionen(z: dict) -> dict:
    """Was darf die angemeldete Person mit diesem Bewirtungsbeleg tun?"""
    st = z["status"]
    u = ist_unternehmer()
    selbst = z["nutzer_id"] == ich()["id"]
    mitarbeiter = ist_mitarbeiter(alle_nutzer().get(z["nutzer_id"]))
    pruefer = mitarbeiter and not selbst and (u or prueft_bewirtung_fuer(z))
    return {
        "bearbeiten": selbst and st == "entwurf",
        "festschreiben": selbst and st == "entwurf",
        "freigeben": pruefer and st == "festgeschrieben",
        "stornieren": not z["erstattet_am"] and (
            (st == "festgeschrieben" and (selbst or pruefer))
            or (st == "freigegeben" and (pruefer or (u and not mitarbeiter)))),
        "erstatten": u and st == "freigegeben" and z["zahlart"] == "privat",
        "loeschen": selbst and st == "entwurf" and not z["festgeschrieben_am"],
        "kopieren": selbst,
        "pdf": st in ("freigegeben", "storniert") and bool(z["pdf"]),
        "vorschau": st in ("entwurf", "festgeschrieben"),
        "pruefer": pruefer,
        "mitarbeiter": mitarbeiter,
        "selbst": selbst,
    }


def _bw_reise_info(z: dict) -> dict | None:
    """Verknüpfte Reise und was die Bewirtung für deren Pauschale bedeutet (für Hinweis und Knopf)."""
    if not z.get("reise_id"):
        return None
    # Ist die verknüpfte Reise storniert und korrigiert worden, gilt ihre gültige Kopie
    r, ersetzt = bw.reise_zum_beleg(z)
    if r is None:
        return {"stand": "fehlt"}
    person = alle_nutzer().get(z["nutzer_id"])
    info = {"reise": r, "ersetzt": ersetzt, "text": bw.reise_text(r),
            "link": url_for("rk.reise", reise_id=r["id"]) if darf_reise(r) else None,
            "mahlzeit": bw.MAHLZEITEN.get(z.get("mahlzeit") or ""), "kuerzung": bw.KUERZUNG_TEXT.get(z.get("mahlzeit") or ""),
            "arbeitnehmer": als_arbeitnehmer(person, einstellungen())}
    if r["status"] == "storniert":
        info["stand"] = "storniert"
    elif not info["arbeitnehmer"]:
        info["stand"] = "unternehmer"
    elif not z.get("selbst_dabei"):
        info["stand"] = "nicht_dabei"
    elif not info["mahlzeit"]:
        info["stand"] = "ohne_mahlzeit"
    elif not bw.tag_in_reise(r, z["tag"]):
        info["stand"] = "ausserhalb"
    elif bw.mahlzeit_angekreuzt(r, z["tag"], z["mahlzeit"]):
        info["stand"] = "angekreuzt"
    elif r["status"] == "entwurf" and not r["abrechnung_id"] and darf(r["nutzer_id"]):
        info["stand"] = "ankreuzen"
    else:
        info["stand"] = "fest"
    return info


def _bw_offen(reisen: list[dict]) -> dict[int, list[dict]]:
    """Je Reise (von Arbeitnehmern) die Bewirtungen, deren Mahlzeit dort nicht angekreuzt ist."""
    e = einstellungen()
    personen = alle_nutzer()
    return bw.offene_mahlzeiten([r for r in reisen if als_arbeitnehmer(personen.get(r["nutzer_id"]), e)])


def _bw_listeneintrag(z: dict) -> dict:
    return dict(z, gesamt_text=bw.geld(bw.gesamt(z), z["waehrung"]), gesamt_eur=bw.gesamt_eur(z),
                personen=bw.anzahl_personen(z))


def _person_zu(benutzername: str | None) -> dict | None:
    if not benutzername:
        return None
    return next((n for n in alle_nutzer().values() if n["benutzername"].lower() == benutzername.lower()), None)


def _bw_pdf(z: dict, vorschau: bool) -> bytes:
    """PDF des Belegs aus dem gespeicherten Stand. Die Unterschrift der bewirtenden Person steht nur darauf, wenn sie
    beim Festschreiben hinterlegt war und es noch ist; die der freigebenden Person, wenn sie eine hinterlegt hat."""
    e = einstellungen()
    gast = alle_nutzer().get(z["nutzer_id"])
    mitarbeiter = ist_mitarbeiter(gast)
    try:
        vermerk = json.loads(z.get("unterschrift_json") or "{}")
    except json.JSONDecodeError:
        vermerk = {}
    bild = unterschrift.laden(z["nutzer_id"]) if vermerk.get("bewirtende") else None
    pruefer = None
    freigeber = _person_zu(z.get("freigegeben_von"))
    if mitarbeiter and z.get("freigegeben_am") and freigeber:
        pruefer = {"name": wer_text(freigeber["benutzername"]), "benutzername": freigeber["benutzername"],
                   "am": z["freigegeben_am"], "unterschrift": unterschrift.laden(freigeber["id"])}
    anlagen = []
    for a in bw.anlagen(z["id"]):
        pfad = bw.anlage_pfad(a["original"] if a["typ"] == "pdf" else a["aufbereitet"])
        if pfad is not None:
            anlagen.append({"typ": a["typ"], "pfad": pfad, "art": a["art"], "art_text": a["art_text"],
                            "seiten": a["seiten"]})
    r, _ = bw.reise_zum_beleg(z)  # bei korrigierter Reise die gültige Kopie
    reise = bw.reise_text(r).replace(" · ", ", ") if r is not None else ""
    return pdf.erzeuge_bewirtung(b=z, e=e, logo=marke.logo_pfad("pdf", e), gastgeber=anzeigename(gast),
                                 benutzername=gast["benutzername"] if gast else "", unterschrift=bild,
                                 mitarbeiter=mitarbeiter, pruefer=pruefer, vorschau=vorschau, anlagen=anlagen,
                                 reise=reise)


def _bw_status_setzen(z: dict, neu: str, **felder) -> None:
    werte = dict(felder, status=neu)
    verbindung().execute(f"UPDATE bewirtungen SET {', '.join(k + ' = ?' for k in werte)}, geaendert = ? WHERE id = ?",
                         list(werte.values()) + [jetzt(), z["id"]])
    aktion = {"festgeschrieben": "Bewirtungsbeleg festgeschrieben", "freigegeben": "Bewirtungsbeleg freigegeben",
              "storniert": "Bewirtungsbeleg storniert"}[neu]
    protokolliere(aktion, z["nr"], werte)


def _bw_abschliessen(z: dict, felder: dict) -> str | None:
    """Beleg freigeben: PDF aus dem endgültigen Stand erzeugen, ablegen und den Status setzen. Liefert eine
    Fehlermeldung oder None. Gelingt das PDF nicht, bleibt der Beleg, wie er war."""
    neu = dict(z, **felder, status="freigegeben")
    name = bw.pdf_name(neu)
    pfad = bewirtungsdatei(name)
    try:
        if pfad is None:
            raise ValueError(name)
        daten = _bw_pdf(neu, vorschau=False)
        pfad.write_bytes(daten)
    except Exception:  # noqa: BLE001 – Status nur ändern, wenn das PDF wirklich da ist
        current_app.logger.exception("PDF für Bewirtungsbeleg %s nicht erstellt", z["nr"])
        return f"Das PDF für {z['nr']} ließ sich nicht erstellen. Der Beleg ist unverändert; bitte noch einmal versuchen."
    _bw_status_setzen(z, "freigegeben", **felder, pdf=name, pdf_pruefsumme=hashlib.sha256(daten).hexdigest())
    return None


def _bw_festschreiben(z: dict) -> tuple[str | None, str]:
    """Festschreiben = elektronisch unterschreiben. Liefert (Fehler, Erfolgsmeldung)."""
    jetzt_text = jetzt()
    felder = {"festgeschrieben_am": jetzt_text,
              "unterschrift_json": json.dumps({"bewirtende": unterschrift.hochgeladen_am(z["nutzer_id"]) is not None})}
    if ist_mitarbeiter(alle_nutzer().get(z["nutzer_id"])):
        _bw_status_setzen(z, "festgeschrieben", **felder)
        return None, (f"Bewirtungsbeleg {z['nr']} festgeschrieben und unterschrieben. Er wartet jetzt auf die Freigabe; "
                      "danach steht das PDF bereit.")
    felder.update(freigegeben_am=jetzt_text, freigegeben_von=ich()["benutzername"])
    fehler = _bw_abschliessen(z, felder)
    return fehler, (f"Bewirtungsbeleg {z['nr']} festgeschrieben und unterschrieben. Das PDF steht bereit – lade es "
                    "zusammen mit der Rechnung in DATEV Unternehmen online hoch.")


def _bw_storno_pdf(z: dict) -> str | None:
    """Dateiname der Kopie mit STORNIERT-Vermerk (legt sie bei Bedarf an)."""
    if z["status"] != "storniert" or not z["pdf"]:
        return None
    name = z["pdf_storno"] or bw.storno_name(z)
    ziel, quelle = bewirtungsdatei(name), bewirtungsdatei(z["pdf"])
    if ziel is None or quelle is None or not quelle.is_file():
        abort(404)
    if not ziel.exists():
        pdf.stempel_storniert(quelle, ziel, datum(z["storniert_am"] or jetzt()))
        con = verbindung()
        con.execute("UPDATE bewirtungen SET pdf_storno = ? WHERE id = ?", (name, z["id"]))
        con.commit()
    return name


@bp.route("/bewirtung")
def bewirtungen():
    heute = date.today()
    jahr = request.args.get("jahr", type=int) or heute.year
    wer, ids, wer_titel = _personenwahl(request.args.get("wer"))
    platz = ", ".join("?" for _ in ids) or "NULL"
    zeilen = [_bw_listeneintrag(dict(z)) for z in verbindung().execute(
        f"SELECT * FROM bewirtungen WHERE nutzer_id IN ({platz}) ORDER BY tag DESC, id DESC", ids)]
    jahre = sorted({int(z["tag"][:4]) for z in zeilen} | {heute.year}, reverse=True)
    monate: dict[int, list] = {}
    summe = {"anzahl": 0, "eur": 0, "offen": 0}
    for z in zeilen:
        if int(z["tag"][:4]) != jahr:
            continue
        monate.setdefault(int(z["tag"][5:7]), []).append(z)
        if z["status"] == "storniert":
            continue
        summe["anzahl"] += 1
        summe["eur"] += z["gesamt_eur"]
        summe["offen"] += z["status"] != "freigegeben"
    gruppen = [{"monat": m, "name": monatsname(jahr, m), "belege": monate[m],
                "summe": sum(z["gesamt_eur"] for z in monate[m] if z["status"] != "storniert")}
               for m in sorted(monate, reverse=True)]
    namen = {i: anzeigename(n) for i, n in alle_nutzer().items()}
    return render_template("bewirtungen.html", jahr=jahr, jahre=jahre, gruppen=gruppen, summe=summe, wer=wer,
                           wer_titel=wer_titel, namen=namen, personen=_andere_personen(), einzelperson=wer.isdigit())


def _bw_eingabe(werte: dict) -> dict:
    """Beträge als Text fürs Formular."""
    return {k: (euro(werte[k], False) if werte.get(k) else "") for k in ("betrag", "trinkgeld", "betrag_eur")}


@bp.route("/bewirtung/neu", methods=["GET", "POST"])
@bp.route("/bewirtung/<int:bw_id>", methods=["GET", "POST"])
def bewirtung(bw_id=None):
    con = verbindung()
    zeile = _bewirtung_laden(bw_id) if bw_id is not None else None
    kopie = None
    if zeile is None:
        kopie_id = request.values.get("kopie", type=int) or request.form.get("kopie_von", type=int)
        if kopie_id:
            k = con.execute("SELECT * FROM bewirtungen WHERE id = ?", (kopie_id,)).fetchone()
            kopie = dict(k) if k and k["nutzer_id"] == ich()["id"] else None
    aktionen = _bw_aktionen(zeile) if zeile else {}
    aenderbar = zeile is None or aktionen["bearbeiten"]
    person = alle_nutzer().get(zeile["nutzer_id"]) if zeile else ich()

    def formular(werte, teilnehmer_text, eingabe):
        if zeile and not darf(zeile["nutzer_id"]):
            g.menue = "freigabe"  # die Assistenz kommt von der Freigabe-Liste
        zurueck_url = (url_for("rk.bewirtungen", jahr=(werte.get("tag") or "")[:4] or None,
                               wer=_ansicht_fuer(person["id"])) if darf(person["id"]) else url_for("rk.freigabe"))
        antwort = make_response(render_template("bewirtung.html", b=werte, teilnehmer_text=teilnehmer_text, eingabe=eingabe,
                               uebersicht=_bw_listeneintrag(werte) if zeile else {},
                               fest=not aenderbar, aktionen=aktionen, person=person, kopie=kopie,
                               laender=bw.laender(), waehrungen=bw.WAEHRUNGEN, zahlarten=bw.ZAHLARTEN,
                               nachweise=bw.NACHWEISE, zurueck_url=zurueck_url,
                               vorschlaege=bw.vorschlaege(None if ist_unternehmer() else ich()["id"]),
                               hat_unterschrift=unterschrift.hochgeladen_am(ich()["id"]) is not None,
                               zeitnah=bw.ZEITNAH_TAGE, anlagen=bw.anlagen(zeile["id"]) if zeile else [],
                               anlage_arten=bw.ANLAGE_ARTEN, max_anlagen=bw.MAX_ANLAGEN,
                               reisen=bw.reisen_zur_auswahl(person["id"], werte.get("reise_id")),
                               mahlzeiten=bw.MAHLZEITEN, reise_info=_bw_reise_info(werte) if zeile else None,
                               kopien=_sichtbare_belege("kopie_von = ?", bw_id) if bw_id else [],
                               quelle=next(iter(_sichtbare_belege("id = ?", zeile["kopie_von"])), None)
                               if zeile and zeile["kopie_von"] else None, ocr_daten=belegtext.SPRACHDATEN))
        if aenderbar:  # Texterkennung auf den Rechnungsfotos (rk/static/belegtext.js)
            antwort.headers["Content-Security-Policy"] = schutz.CSP_TEXTERKENNUNG
        return antwort

    if request.method == "POST":
        if not aenderbar:
            if zeile["status"] == "entwurf":
                flash(f"Nur {anzeigename(person)} selbst kann diesen Entwurf ändern und unterschreiben.", "fehler")
            else:
                flash("Dieser Bewirtungsbeleg ist festgeschrieben und kann nicht mehr geändert werden. "
                      "Du kannst ihn stornieren und eine Kopie zum Korrigieren erstellen.", "fehler")
            return redirect(url_for("rk.bewirtung", bw_id=bw_id))
        daten, fehler, hinweise = bw.formular_daten(request.form)
        daten["reise_id"] = request.form.get("reise_id", type=int) or None
        reise_fehler = bw.reise_pruefen(daten["reise_id"], person["id"], daten["tag"])
        if reise_fehler:
            fehler.append(reise_fehler)
        elif daten["reise_id"] and not daten["mahlzeit"] and daten["selbst_dabei"] \
                and als_arbeitnehmer(person, einstellungen()):
            hinweise.append("Wähl noch die Mahlzeit, dann zeigt PauschPilot, ob die Verpflegungspauschale der Reise "
                            "gekürzt werden muss.")
        if request.form.get("nur_pruefen"):
            # Vor dem Hochladen gewählter Dateien (rk/static/app.js): nur sagen, ob gespeichert werden könnte – so
            # gehen Dateien und vorab erkannter Text nicht verloren, wenn noch etwas fehlt. Speichert nichts.
            return jsonify({"ok": not fehler, "fehler": fehler})
        dateien = [d for d in request.files.getlist("dateien") if d and d.filename]
        if fehler:
            for f in fehler:
                flash(f, "fehler")
            if dateien:
                flash("Die gewählten Dateien wurden noch nicht übernommen. Bitte wähl sie nach dem Korrigieren noch "
                      "einmal aus.", "fehler")
            werte = dict(zeile or {}, **daten)
            eingabe = {k: request.form.get(k, "") for k in ("betrag", "trinkgeld", "betrag_eur")}
            return formular(werte, request.form.get("teilnehmer", ""), eingabe)
        spalten = ["tag", "lokal", "anschrift", "land", "anlass", "teilnehmer_json", "selbst_dabei", "waehrung", "betrag",
                   "trinkgeld", "betrag_eur", "trinkgeld_nachweis", "zahlart", "rechnung_nr", "handschriftlich",
                   "begruendung", "notiz", "reise_id", "mahlzeit"]
        if zeile:
            con.execute(f"UPDATE bewirtungen SET {', '.join(s + ' = ?' for s in spalten)}, geaendert = ? WHERE id = ?",
                        [daten[s] for s in spalten] + [jetzt(), bw_id])
            nr = zeile["nr"]
            protokolliere("Bewirtungsbeleg geändert", nr, {"vorher": {s: zeile[s] for s in spalten}, "nachher": daten})
        else:
            nr = bw.naechste_nr(int(daten["tag"][:4]))
            con.execute(f"INSERT INTO bewirtungen (nr, nutzer_id, {', '.join(spalten)}, erstellt, geaendert, status, "
                        f"kopie_von) VALUES (?, ?, {', '.join('?' for _ in spalten)}, ?, ?, 'entwurf', ?)",
                        [nr, ich()["id"]] + [daten[s] for s in spalten] + [jetzt(), jetzt(), kopie["id"] if kopie else None])
            protokolliere("Bewirtungsbeleg angelegt", nr, dict(daten, kopie_von=kopie["nr"] if kopie else None))
        con.commit()
        gespeichert = dict(con.execute("SELECT * FROM bewirtungen WHERE nr = ?", (nr,)).fetchone())
        for h in hinweise:
            flash(h, "warn")
        flash(f"Bewirtungsbeleg {nr} gespeichert.", "ok")
        if kopie and not zeile:
            try:
                bw.anlagen_kopieren(kopie, gespeichert)
            except (belegbild.BildFehler, OSError) as err:
                flash(f"Die Anlagen von {kopie['nr']} ließen sich nicht übernehmen: {err}", "fehler")
            con.commit()
        _bw_dateien_uebernehmen(gespeichert, dateien, request.form.get("anlage_art"),
                                bw.vorab_texte(request.form.get("ocr_vorab")))
        if request.form.get("festschreiben"):
            schreibsperre()  # die commits oben haben die Sperre gelöst – Stand unter neuer Sperre lesen
            aktuell = con.execute("SELECT * FROM bewirtungen WHERE id = ?", (gespeichert["id"],)).fetchone()
            if aktuell is None:  # inzwischen in einem anderen Fenster gelöscht
                flash(f"Bewirtungsbeleg {nr} gibt es nicht mehr.", "fehler")
                return redirect(url_for("rk.bewirtungen"))
            aktuell = dict(aktuell)
            if _bw_aktionen(aktuell)["festschreiben"]:
                for h in bw.festschreib_hinweise(aktuell):
                    flash(h, "warn")
                fehler_fest, meldung = _bw_festschreiben(aktuell)
                con.commit()
                flash(fehler_fest or meldung, "fehler" if fehler_fest else "ok")
        return redirect(url_for("rk.bewirtung", bw_id=gespeichert["id"]))

    if zeile:
        werte = dict(zeile)
    elif kopie:
        werte = {k: kopie[k] for k in ("tag", "lokal", "anschrift", "land", "anlass", "teilnehmer_json", "selbst_dabei",
                                       "waehrung", "betrag", "trinkgeld", "betrag_eur", "trinkgeld_nachweis", "zahlart",
                                       "rechnung_nr", "handschriftlich", "begruendung", "notiz", "reise_id", "mahlzeit")}
        werte["nr"] = ""
    else:
        werte = {"nr": "", "tag": date.today().isoformat(), "lokal": "", "anschrift": "", "land": INLAND, "anlass": "",
                 "teilnehmer_json": "[]", "selbst_dabei": 1, "waehrung": "EUR", "betrag": 0, "trinkgeld": 0,
                 "betrag_eur": None, "trinkgeld_nachweis": "", "zahlart": "firma", "rechnung_nr": "",
                 "handschriftlich": 0, "begruendung": "", "notiz": "", "reise_id": None, "mahlzeit": ""}
        reise_vorlage = request.args.get("reise", type=int)
        if reise_vorlage:  # „Bewirtung zu dieser Reise“ von der Reise aus
            r = con.execute("SELECT * FROM reisen WHERE id = ? AND nutzer_id = ?", (reise_vorlage, ich()["id"])).fetchone()
            if r is not None:
                werte.update(reise_id=r["id"], tag=r["beginn"][:10], land=r["land"])
    return formular(werte, bw.teilnehmer_text(werte), _bw_eingabe(werte))


@bp.route("/bewirtung/<int:bw_id>/mahlzeit", methods=["POST"])
def bewirtung_mahlzeit(bw_id):
    """Die Mahlzeit der Bewirtung in der verknüpften Reise ankreuzen (nur Arbeitnehmer, Reise im Entwurf)."""
    z = _bewirtung_laden(bw_id)
    info = _bw_reise_info(z)
    ziel = url_for("rk.bewirtung", bw_id=bw_id)
    if not info or info["stand"] != "ankreuzen":
        flash("Die Mahlzeit lässt sich hier nicht in die Reise übernehmen.", "fehler")
        return redirect(ziel)
    r = info["reise"]
    bw.mahlzeit_ankreuzen(r, z["tag"], z["mahlzeit"], z["nr"])
    verbindung().commit()
    flash(f"{info['mahlzeit']} am {datum(z['tag'])} in Reise {r['nr']} angekreuzt. Die Verpflegungspauschale dieses "
          f"Tages ist jetzt um {info['kuerzung']} des vollen Tagessatzes gekürzt.", "ok")
    return redirect(ziel)


def _bw_ziel(bw_id: int) -> str:
    return _zurueck(request.form.get("zurueck"), url_for("rk.bewirtung", bw_id=bw_id))


@bp.route("/bewirtung/<int:bw_id>/festschreiben", methods=["POST"])
def bewirtung_festschreiben(bw_id):
    z = _bewirtung_laden(bw_id)
    ziel = _bw_ziel(bw_id)
    if not _bw_aktionen(z)["festschreiben"]:
        flash(f"Bewirtungsbeleg {z['nr']} kann nicht festgeschrieben werden. Das kann nur die bewirtende Person, "
              "solange er ein Entwurf ist.", "fehler")
        return redirect(ziel)
    for h in bw.festschreib_hinweise(z):
        flash(h, "warn")
    fehler, meldung = _bw_festschreiben(z)
    verbindung().commit()
    flash(fehler or meldung, "fehler" if fehler else "ok")
    return redirect(ziel)


@bp.route("/bewirtung/<int:bw_id>/freigeben", methods=["POST"])
@nur_pruefer
def bewirtung_freigeben(bw_id):
    z = _bewirtung_laden(bw_id)
    ziel = _bw_ziel(bw_id)
    if not _bw_aktionen(z)["freigeben"]:
        flash(f"Bewirtungsbeleg {z['nr']} kann nicht freigegeben werden.", "fehler")
        return redirect(ziel)
    fehler = _bw_abschliessen(z, {"freigegeben_am": jetzt(), "freigegeben_von": ich()["benutzername"]})
    verbindung().commit()
    flash(fehler or f"Bewirtungsbeleg {z['nr']} freigegeben. Das PDF steht bereit.", "fehler" if fehler else "ok")
    return redirect(ziel)


@bp.route("/bewirtung/<int:bw_id>/stornieren", methods=["POST"])
def bewirtung_stornieren(bw_id):
    z = _bewirtung_laden(bw_id)
    ziel = _bw_ziel(bw_id)
    if not _bw_aktionen(z)["stornieren"]:
        grund = ("Er ist schon als erstattet vermerkt – nimm zuerst den Vermerk zurück." if z["erstattet_am"]
                 else "Das ist in diesem Status oder mit deiner Rolle nicht möglich.")
        flash(f"Bewirtungsbeleg {z['nr']} kann nicht storniert werden. {grund}", "fehler")
        return redirect(ziel)
    _bw_status_setzen(z, "storniert", storniert_am=jetzt(), storniert_von=ich()["benutzername"],
                      storno_grund=(request.form.get("grund") or "").strip()[:300] or None)
    con = verbindung()
    con.commit()
    if z["pdf"]:
        try:
            _bw_storno_pdf(dict(con.execute("SELECT * FROM bewirtungen WHERE id = ?", (bw_id,)).fetchone()))
        except Exception as fehler:  # noqa: BLE001 – Storno gilt trotzdem; die Kopie entsteht beim Abruf erneut
            current_app.logger.warning("Storno-PDF für %s nicht erzeugt: %s", z["nr"], fehler)
    flash(f"Bewirtungsbeleg {z['nr']} storniert. Er bleibt im Verlauf; für eine korrigierte Fassung „Kopie erstellen“ "
          "nutzen." + (" War das PDF schon beim Steuerberater, gib ihm Bescheid." if z["pdf"] else ""), "ok")
    return redirect(ziel)


@bp.route("/bewirtung/<int:bw_id>/erstattet", methods=["POST"])
@nur_unternehmer
def bewirtung_erstattet(bw_id):
    z = _bewirtung_laden(bw_id)
    ziel = _bw_ziel(bw_id)
    if not _bw_aktionen(z)["erstatten"]:
        flash(f"Bewirtungsbeleg {z['nr']}: Eine Erstattung gibt es nur bei privat bezahlten, freigegebenen Belegen.",
              "fehler")
        return redirect(ziel)
    wert = date.today().isoformat() if request.form.get("erstattet") == "1" else None
    con = verbindung()
    con.execute("UPDATE bewirtungen SET erstattet_am = ? WHERE id = ?", (wert, bw_id))
    protokolliere("Erstattung vermerkt" if wert else "Erstattung zurückgenommen", z["nr"], {"erstattet_am": wert})
    con.commit()
    return redirect(ziel)


@bp.route("/bewirtung/<int:bw_id>/loeschen", methods=["POST"])
def bewirtung_loeschen(bw_id):
    z = _bewirtung_laden(bw_id)
    if not _bw_aktionen(z)["loeschen"]:
        flash("Dieser Bewirtungsbeleg war schon festgeschrieben und bleibt deshalb erhalten. "
              "Du kannst ihn stornieren und eine Kopie zum Korrigieren erstellen.", "fehler")
        return redirect(url_for("rk.bewirtung", bw_id=bw_id))
    con = verbindung()
    bw.anlagen_entfernen(z)
    con.execute("DELETE FROM bewirtungen WHERE id = ?", (bw_id,))
    protokolliere("Bewirtungsbeleg gelöscht", z["nr"], z)
    con.commit()
    flash(f"Bewirtungsbeleg {z['nr']} gelöscht.", "ok")
    return redirect(url_for("rk.bewirtungen", jahr=z["tag"][:4]))


def _bw_dateien_uebernehmen(z: dict, dateien: list, art: str | None, vorab: list | None = None) -> None:
    """Hochgeladene Fotos oder PDFs an einen Entwurf hängen. Fehler je Datei als Meldung. `vorab`: vor dem Speichern
    im Browser erkannte Texte (bw.vorab_texte) – passt einer zu einer Datei, wird er mit ihr gespeichert."""
    con = verbindung()
    for datei in dateien:
        name = datei.filename or "Datei"
        try:
            inhalt = datei.read()
            anlage, hinweise = bw.anlage_hinzufuegen(z, inhalt, name, art or "rechnung")
            if vorab and anlage["typ"] != "pdf":
                bw.vorab_uebernehmen(z, anlage, vorab)
        except belegbild.BildFehler as err:
            flash(f"„{name}“ wurde nicht übernommen: {err}", "fehler")
            continue
        except OSError:
            current_app.logger.exception("Anlage für %s nicht gespeichert", z["nr"])
            flash(f"„{name}“ ließ sich nicht speichern. Bitte noch einmal versuchen.", "fehler")
            continue
        con.commit()
        for h in hinweise:
            flash(h, "warn")
        flash(f"„{name}“ angehängt.", "ok")


def _bw_anlage_laden(bw_id: int, anlage_id: int) -> tuple[dict, dict]:
    z = _bewirtung_laden(bw_id)
    a = bw.anlage_laden(bw_id, anlage_id)
    if a is None:
        abort(404)
    return z, a


@bp.route("/bewirtung/<int:bw_id>/anlage/<int:anlage_id>", methods=["GET", "POST"])
def bewirtung_anlage(bw_id, anlage_id):
    """Ecken prüfen und nachziehen, drehen, Farbe oder Graustufen – nur im Entwurf durch die bewirtende Person."""
    z, a = _bw_anlage_laden(bw_id, anlage_id)
    if a["typ"] == "pdf":
        abort(404)
    aenderbar = _bw_aktionen(z)["bearbeiten"]
    if request.method == "POST":
        if not aenderbar:
            flash("Der Beleg ist festgeschrieben; die Anlagen lassen sich nicht mehr ändern.", "fehler")
            return redirect(url_for("rk.bewirtung", bw_id=bw_id))
        aktion = request.form.get("aktion", "speichern")
        drehung = a["drehung"]
        if aktion == "links":
            drehung -= 90
        elif aktion == "rechts":
            drehung += 90
        try:
            if aktion == "automatisch":
                sicher = bw.anlage_bearbeiten(z, a, automatisch=True, farbe=bool(request.form.get("farbe")))
                flash("Ränder neu erkannt." if sicher else "Die Ränder ließen sich nicht sicher erkennen – es gilt das "
                      "ganze Bild. Zieh die Ecken bitte von Hand.", "ok" if sicher else "warn")
            else:
                if aktion == "ganz":
                    ecken = belegbild.GANZ
                else:
                    try:
                        ecken = belegbild.ecken_pruefen(json.loads(request.form.get("ecken") or "null"))
                    except json.JSONDecodeError:
                        ecken = None
                bw.anlage_bearbeiten(z, a, ecken, drehung, bool(request.form.get("farbe")))
                if aktion == "speichern":
                    verbindung().commit()
                    flash("Anlage übernommen.", "ok")
                    return redirect(url_for("rk.bewirtung", bw_id=bw_id) + "#anlagen")
        except belegbild.BildFehler as err:
            flash(str(err), "fehler")
        verbindung().commit()
        return redirect(url_for("rk.bewirtung_anlage", bw_id=bw_id, anlage_id=anlage_id))
    a = bw.anlage_laden(bw_id, anlage_id)
    ansicht = bw.anlage_pfad(a["ansicht"])
    groesse = (1, 1)
    if ansicht is not None:
        from PIL import Image
        with Image.open(ansicht) as bild:
            groesse = bild.size
    if not darf(z["nutzer_id"]):
        g.menue = "freigabe"
    return render_template("bewirtung_anlage.html", b=z, a=a, aenderbar=aenderbar, groesse=groesse,
                           ecken=json.loads(a["ecken_json"] or "null") or belegbild.GANZ)


@bp.route("/bewirtung/<int:bw_id>/anlage/<int:anlage_id>/entfernen", methods=["POST"])
def bewirtung_anlage_entfernen(bw_id, anlage_id):
    z, a = _bw_anlage_laden(bw_id, anlage_id)
    if not _bw_aktionen(z)["bearbeiten"]:
        flash("Der Beleg ist festgeschrieben; die Anlagen bleiben erhalten.", "fehler")
    else:
        bw.anlage_entfernen(z, a)
        verbindung().commit()
        flash(f"„{a['dateiname'] or a['art_text']}“ entfernt.", "ok")
    return redirect(url_for("rk.bewirtung", bw_id=bw_id) + "#anlagen")


@bp.route("/bewirtung/foto-vorschau", methods=["POST"])
def bewirtung_foto_vorschau():
    """„Angaben übernehmen“ vor dem Speichern: ein gewähltes, noch nicht gespeichertes Foto aufbereiten (gerade ziehen,
    gut lesbar machen) und zurückgeben – genau wie beim Anhängen, aber ohne etwas zu speichern. Den Text erkennt
    danach der Browser (rk/static/belegtext.js). Felder: datei, optional ecken (JSON, von Hand korrigiert) und drehung.
    Kopfzeilen: X-PauschPilot-Stand (Stand der Fassung), X-PauschPilot-Pruefsumme (SHA-256 der Datei – daran erkennt
    der Server beim Speichern, zu welcher Datei ein vorab erkannter Text gehört), X-PauschPilot-Ecken, -Drehung und
    -Erkannt (Ränder sicher erkannt)."""
    datei = request.files.get("datei")
    if datei is None:
        return jsonify({"ok": False, "fehler": ["Kein Foto übermittelt."]}), 400
    try:
        ecken = belegbild.ecken_pruefen(json.loads(request.form.get("ecken") or "null"))
    except (ValueError, RecursionError):
        ecken = None
    try:
        daten = datei.read(belegbild.MAX_DATEI + 1)
        v = bw.foto_vorschau(daten, ecken, request.form.get("drehung", 0, type=int))
    except belegbild.BildFehler as err:
        return jsonify({"ok": False, "fehler": [str(err)]}), 400
    antwort = Response(v["jpeg"], mimetype="image/jpeg")
    antwort.headers["X-PauschPilot-Stand"] = v["stand"]
    antwort.headers["X-PauschPilot-Pruefsumme"] = hashlib.sha256(daten).hexdigest()  # wie bei der Anlage
    antwort.headers["X-PauschPilot-Ecken"] = json.dumps(v["ecken"])
    antwort.headers["X-PauschPilot-Drehung"] = str(v["drehung"])
    antwort.headers["X-PauschPilot-Erkannt"] = "1" if v["erkannt"] else "0"
    antwort.headers["Cache-Control"] = "private, no-store"
    return antwort


@bp.route("/bewirtung/<int:bw_id>/anlage/<int:anlage_id>/ecken", methods=["POST"])
def bewirtung_anlage_ecken(bw_id, anlage_id):
    """Ränder einer gespeicherten Foto-Anlage im Fenster „Angaben übernehmen“ korrigieren (rk/static/belegtext.js) –
    wie auf der Seite „Ecken prüfen“, aber als JSON. Body: {"ecken": [[x, y] × 4], "drehung": 0|90|180|270} speichert;
    {"nur_erkennen": true} liefert nur die automatisch erkannten Ecken (speichert nichts). Nur im Entwurf durch die
    bewirtende Person. Antwort: Stand, Ecken, Drehung, Bildadresse."""
    z, a = _bw_anlage_laden(bw_id, anlage_id)
    if a["typ"] == "pdf":
        abort(404)
    if not _bw_aktionen(z)["bearbeiten"]:
        return jsonify({"ok": False, "fehler": ["Der Beleg ist festgeschrieben oder gehört jemand anderem – die Ränder "
                                                "lassen sich nicht ändern."]}), 403
    try:
        daten = request.get_json(silent=True)
    except RecursionError:
        daten = None
    daten = daten if isinstance(daten, dict) else {}
    try:
        if daten.get("nur_erkennen") is True:
            verbindung().rollback()  # speichert nichts – andere sollen während der Erkennung nicht warten
            ecken, erkannt = bw.anlage_ecken_erkennen(a)
            return jsonify({"ok": True, "ecken": ecken, "erkannt": erkannt})
        drehung = daten.get("drehung", a["drehung"])
        if isinstance(drehung, bool) or not isinstance(drehung, int) or drehung % 90:
            return jsonify({"ok": False, "fehler": ["Ungültige Drehung."]}), 400
        ecken = belegbild.ecken_pruefen(daten.get("ecken"))
        if ecken is None:
            return jsonify({"ok": False, "fehler": ["Ungültige Ecken."]}), 400
        erkannt = bw.anlage_bearbeiten(z, a, ecken, drehung)
    except belegbild.BildFehler as err:
        return jsonify({"ok": False, "fehler": [str(err)]}), 400
    verbindung().commit()
    a = bw.anlage_laden(bw_id, anlage_id)
    return jsonify({"ok": True, "stand": a["stand"], "ecken": json.loads(a["ecken_json"]), "drehung": a["drehung"],
                    "erkannt": erkannt,
                    "bild": url_for("rk.bewirtung_anlage_datei", bw_id=bw_id, anlage_id=anlage_id, variante="bild")
                    + f"?v={a['stand']}"})


@bp.route("/bewirtung/<int:bw_id>/anlage/<int:anlage_id>/text", methods=["GET", "POST"])
def bewirtung_anlage_text(bw_id, anlage_id):
    """Erkannter Text eines Fotos (Texterkennung im Browser, rk/static/belegtext.js): lesen oder – nur im Entwurf durch
    die bewirtende Person – nach der Erkennung speichern. Antwort immer JSON mit „zeilen“ (oder null)."""
    z, a = _bw_anlage_laden(bw_id, anlage_id)
    if a["typ"] == "pdf":
        abort(404)
    if request.method == "POST":
        if not _bw_aktionen(z)["bearbeiten"]:
            return jsonify({"ok": False, "fehler": ["Der Beleg ist festgeschrieben oder gehört jemand anderem – "
                                                    "der erkannte Text wird nicht gespeichert."]}), 403
        # Höchstens MAX_ANFRAGE lesen – auch wenn die Länge nicht angekündigt ist (stückweise Übertragung)
        rohdaten = b"" if (request.content_length or 0) > belegtext.MAX_ANFRAGE else \
            request.stream.read(belegtext.MAX_ANFRAGE + 1)
        if (request.content_length or 0) > belegtext.MAX_ANFRAGE or len(rohdaten) > belegtext.MAX_ANFRAGE:
            return jsonify({"ok": False, "fehler": ["Das Ergebnis der Texterkennung ist zu groß."]}), 413
        try:
            roh = json.loads(rohdaten or b"null")
        except (ValueError, UnicodeDecodeError, RecursionError):
            roh = None
        daten = roh if isinstance(roh, dict) else {}
        try:
            zeilen = bw.anlage_text_speichern(a, daten, str(daten.get("stand") or ""))
        except belegtext.TextFehler as err:
            return jsonify({"ok": False, "fehler": [str(err)]}), 400
        verbindung().commit()
        return jsonify({"ok": True, "stand": a["stand"], "zeilen": zeilen})
    antwort = jsonify({"ok": True, "stand": a["stand"], "zeilen": bw.anlage_text(a)})
    antwort.headers["Cache-Control"] = "private, no-store"
    return antwort


@bp.route("/bewirtung/<int:bw_id>/anlage/<int:anlage_id>/<variante>")
def bewirtung_anlage_datei(bw_id, anlage_id, variante):
    """Ansicht (zum Ecken-Ziehen), aufbereitete Fassung oder Original einer Anlage. Mit ?herunterladen=1 als Download
    unter einem lesbaren Namen (Belegnummer, Art, ursprünglicher Dateiname) – z. B. das Original eines freigegebenen
    Belegs."""
    z, a = _bw_anlage_laden(bw_id, anlage_id)
    name = {"ansicht": a["ansicht"], "bild": a["aufbereitet"], "original": a["original"]}.get(variante)
    pfad = bw.anlage_pfad(name) if name else None
    if pfad is None:
        abort(404)
    art = pfad.suffix.lower().lstrip(".")
    mime = {"pdf": "application/pdf", "png": "image/png"}.get(art, "image/jpeg")
    herunterladen = bool(request.args.get("herunterladen"))
    dateiname = f"{a['art_text']}_{pfad.name}"
    if herunterladen:
        stamm = re.sub(r"[^\w.-]+", "_", Path(a.get("dateiname") or "").stem, flags=re.UNICODE).strip("._")[:60]
        dateiname = "_".join(t for t in (z["nr"] or "Entwurf", re.sub(r"\W+", "_", a["art_text"]).strip("_"),
                                         stamm or str(a["id"])) if t) + pfad.suffix.lower()
    antwort = send_file(pfad, mimetype=mime, download_name=dateiname, as_attachment=herunterladen, max_age=0)
    antwort.headers["Cache-Control"] = "private, no-cache"
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    return antwort


@bp.route("/bewirtung/<int:bw_id>/beleg.pdf")
def bewirtung_pdf(bw_id):
    z = _bewirtung_laden(bw_id)
    if not _bw_aktionen(z)["pdf"]:
        abort(404)
    name = z["pdf"] if request.args.get("original") == "1" else (_bw_storno_pdf(z) or z["pdf"])
    pfad = bewirtungsdatei(name)
    if pfad is None or not pfad.is_file():
        abort(404)
    return send_file(pfad, mimetype="application/pdf", download_name=name)


@bp.route("/bewirtung/<int:bw_id>/vorschau.pdf")
def bewirtung_vorschau(bw_id):
    z = _bewirtung_laden(bw_id)
    if not _bw_aktionen(z)["vorschau"]:
        abort(404)
    return Response(_bw_pdf(z, vorschau=True), mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=Vorschau_{z['nr']}.pdf"})


# ---------------------------------------------------------------- Einstellungen
FELDER = ["firma", "firma_strasse", "firma_plz", "firma_ort", "firma_land", "abrechnungsart", "skr", "konto_vma",
          "konto_fahrt", "konto_uebernachtung", "gegenkonto", "an_konto_vma", "an_konto_fahrt",
          "an_konto_uebernachtung", "an_gegenkonto", "datev_berater", "datev_mandant", "wj_beginn_monat",
          "sachkontenlaenge", "diktatkuerzel", "buchung_je", "km_satz", "startort", "logo_kopf", "logo_pdf",
          *farben.FELDER]


EINSTELLUNG_MAX = 200  # Zeichen je Feld der Systemeinstellungen


@bp.route("/einstellungen", methods=["GET", "POST"])
@nur_unternehmer
def einstellungen_seite():
    if request.method == "POST":
        werte = {f: request.form.get(f, "").strip()[:EINSTELLUNG_MAX] for f in FELDER}
        if werte["abrechnungsart"] not in ("unternehmer", "arbeitnehmer"):
            werte["abrechnungsart"] = "unternehmer"
        if werte["buchung_je"] not in ("reise", "monat"):
            werte["buchung_je"] = "reise"
        if werte["wj_beginn_monat"] not in {str(m) for m in range(1, 13)}:
            werte["wj_beginn_monat"] = "1"
        werte["diktatkuerzel"] = werte["diktatkuerzel"][:2]
        if not werte["sachkontenlaenge"]:
            werte["sachkontenlaenge"] = "4"
        elif werte["sachkontenlaenge"] not in {str(n) for n in datev.SACHKONTENLAENGEN}:
            flash("Die Sachkontenlänge muss eine ganze Zahl von 4 bis 8 sein. Der bisherige Wert bleibt.", "fehler")
            werte["sachkontenlaenge"] = str(datev.sachkontenlaenge(einstellungen()))
        if werte["skr"] not in ("03", "04"):
            werte["skr"] = "03"
        try:
            km_satz_ok = 0 <= zahl(werte["km_satz"] or "0,30") <= KM_SATZ_HOECHSTENS
        except ValueError:
            km_satz_ok = False
        if not km_satz_ok:
            flash(f"Der Kilometersatz muss eine Zahl zwischen 0 und {KM_SATZ_HOECHSTENS} € sein. "
                  "Der bisherige Wert bleibt.", "fehler")
            werte["km_satz"] = einstellungen().get("km_satz") or "0,30"
        for art, name in (("kopf", "Kopfzeile"), ("pdf", "Abrechnung")):
            if werte[f"logo_{art}"] not in ("eigen", "keins"):
                werte[f"logo_{art}"] = "keins"
            datei = request.files.get(f"logo_{art}_datei")
            if datei and datei.filename:
                fehler = marke.speichere(art, datei)
                if fehler:
                    flash(f"Logo für die {name}: {fehler}", "fehler")
                else:
                    werte[f"logo_{art}"] = "eigen"
                    protokolliere("Logo hochgeladen", art, {"datei": datei.filename})
            if werte[f"logo_{art}"] == "eigen" and marke.eigene_datei(art) is None:
                flash(f"Für die {name} ist noch kein Logo hochgeladen – bitte eine Datei auswählen.", "fehler")
                werte[f"logo_{art}"] = "keins"
        bisher = einstellungen()
        for f in farben.FELDER:
            werte[f] = werte[f] or farben.werte(bisher)[f]  # leeres Feld = bisherige Farbe behalten
        farbwerte, farbfehler = farben.pruefen(werte)
        if farbfehler:
            for f in farbfehler.values():
                flash(f"{f['text']} Vorschlag: {f['vorschlag']}. Die Farben wurden nicht geändert.", "fehler")
            farbwerte = farben.werte(bisher)
        werte.update(farbwerte)
        speichere_einstellungen(werte)
        flash("Systemeinstellungen gespeichert.", "ok")
        return redirect(url_for("rk.einstellungen_seite"))
    konten = {f"{skr}-{art}": standardkonten(skr, art) for skr in ("03", "04") for art in ("unternehmer", "arbeitnehmer")}
    e = einstellungen()
    vorschau = {art: {"eigen": marke.eigene_datei(art) is not None,
                      "aktiv": marke.logo_pfad(art, e) is not None,
                      "v": marke.version(marke.logo_pfad(art, e))} for art in ("kopf", "pdf")}
    return render_template("einstellungen.html", e=e, konten=konten, vorschau=vorschau, vorlagen=farben.VORLAGEN,
                           farbwerte=farben.werte(e), standardfarben=farben.STANDARD)


@bp.route("/einstellungen/farben", methods=["POST"])
@nur_unternehmer
def farben_vorschau():
    """Live-Vorschau beim Auswählen: berechnete Farbvariablen und Prüfergebnis (speichert nichts)."""
    w, fehler = farben.pruefen(request.form)
    return jsonify({"variablen": farben.variablen(w), "fehler": fehler})


def _steuersatz_pruefen(text: str) -> str | None:
    try:
        satz = zahl(text or "40")
    except ValueError:
        return None
    if not 0 <= satz <= 100:
        return None
    return f"{satz:g}".replace(".", ",")


@bp.route("/statistik")
def statistik_seite():
    me = ich()
    # Reiter „Mitarbeiter“ nur für Unternehmer und nicht auf einem einzelnen PC (dort gibt es keine Mitarbeiter)
    ansicht = request.args.get("ansicht") if ist_unternehmer() and not current_app.config.get("LOKAL") else None
    if ansicht == "mitarbeiter":
        ids = [i for i, n in alle_nutzer().items() if ist_mitarbeiter(n)]
    else:
        ansicht, ids = "eigene", [me["id"]]
    wj_beginn = wj_beginn_monat(einstellungen())  # Wirtschaftsjahr wie in der Buchhaltung (Januar = Kalenderjahr)
    # Beginnt das Wirtschaftsjahr nicht im Januar, lässt sich auf das Kalenderjahr umschalten (?zeit=kalender) –
    # etwa für Mitarbeiter, die ihre Reisen nach Kalenderjahr sehen wollen. Gemerkt wird die Wahl nicht.
    umschaltbar = wj_beginn != 1
    kalender = umschaltbar and request.args.get("zeit") == "kalender"
    beginn = 1 if kalender else wj_beginn
    jahre = statistik.jahre_mit_daten(ids, beginn) or [statistik.wj_jahr(date.today().isoformat(), beginn)]
    jahr = request.args.get("jahr", type=int) or jahre[0]
    if not 2000 <= jahr <= 2100:
        jahr = jahre[0]
    if jahr not in jahre:
        jahre = sorted(set(jahre) | {jahr}, reverse=True)
    try:
        satz = zahl(me.get("steuersatz") or "40")
    except ValueError:
        satz = 40.0
    return render_template("statistik.html", s=statistik.auswerten(jahr, satz, ids, beginn),
                           jahre=[(j, statistik.zeitraum_name(j, beginn)) for j in jahre], jahr=jahr,
                           ansicht=ansicht, mitarbeiter_da=bool(ids) if ansicht == "mitarbeiter" else None,
                           zeige_ersparnis=ist_unternehmer() and ansicht == "eigene",
                           umschaltbar=umschaltbar, zeit="kalender" if kalender else None)


@bp.route("/profil", methods=["GET", "POST"])
def profil():
    me = ich()
    if request.method == "POST":
        name = _einzeilig(request.form.get("name", ""))[:NAME_MAX]
        if not name:
            flash("Bitte trag deinen Namen ein – er steht auf deinen Abrechnungen.", "fehler")
            return redirect(url_for("rk.profil"))
        werte = {"name": name}
        if request.form.get("tipps_feld"):  # nur wenn das Formular den Schalter enthält
            werte["tipps"] = 1 if request.form.get("tipps") else 0
        if ist_unternehmer():
            satz = _steuersatz_pruefen(request.form.get("steuersatz", ""))
            if satz is None:
                flash("Der Steuersatz muss eine Zahl zwischen 0 und 100 sein.", "fehler")
                return redirect(url_for("rk.profil"))
            werte["steuersatz"] = satz
        con = verbindung()
        con.execute(f"UPDATE nutzer SET {', '.join(k + ' = ?' for k in werte)} WHERE id = ?",
                    list(werte.values()) + [me["id"]])
        protokolliere("Profil geändert", me["benutzername"], werte)
        con.commit()
        flash("Profil gespeichert.", "ok")
        return redirect(url_for("rk.profil"))
    return render_template("profil.html", n=me, rolle=ROLLEN.get(me["rolle"], ""),
                           ist_admin=me["benutzername"] == ADMIN, otp=otp_aktiv(me),
                           codes_uebrig=len(_otp_codes(me)), unterschrift_seit=unterschrift.hochgeladen_am(me["id"]),
                           mitarbeiter=ist_mitarbeiter(me), andere_anmeldungen=sitzung.andere(me["id"]))


EINRICHTEN_SEKUNDEN = 15 * 60


def _otp_aussteller() -> str:
    """Name in der Authenticator-App; ein Testsystem bekommt einen eigenen Eintrag."""
    instanz = current_app.config.get("INSTANZ")
    return f"PauschPilot {instanz}" if instanz else "PauschPilot"


def _codes_anzeigen(codes: list[str], neu_eingerichtet: bool):
    return render_template("zwei_faktor_codes.html", codes=codes, neu=neu_eingerichtet,
                           datei="\r\n".join(["PauschPilot – Wiederherstellungscodes für " + ich()["benutzername"],
                                               f"erstellt am {datetime.now():%d.%m.%Y %H:%M}",
                                               "Jeder Code gilt einmal.", ""] + codes) + "\r\n")


@bp.route("/profil/zwei-faktor", methods=["GET", "POST"])
def zwei_faktor_einrichten():
    """Zwei-Faktor-Anmeldung einschalten: QR-Code scannen, Code und Passwort bestätigen."""
    me = ich()
    if otp_aktiv(me):
        return redirect(url_for("rk.profil") + "#zwei-faktor")
    if me["ms_nur"]:
        flash("Du meldest dich mit Microsoft an – weitere Sicherheitsschritte regelt deine Firma bei Microsoft.", "fehler")
        return redirect(url_for("rk.profil"))
    neu = session.get("zf_neu")
    if not neu or time.time() - neu.get("zeit", 0) > EINRICHTEN_SEKUNDEN or neu.get("uid") != me["id"]:
        neu = {"geheimnis": zweifaktor.neues_geheimnis(), "zeit": int(time.time()), "uid": me["id"]}
        session["zf_neu"] = neu
    if request.method == "POST":
        if not passwort_stimmt(me, request.form.get("passwort", "")):
            time.sleep(1)
            flash("Das Passwort stimmt nicht. Die Zwei-Faktor-Anmeldung ist noch nicht eingeschaltet.", "fehler")
        else:
            schritt = zweifaktor.pruefe_code(neu["geheimnis"], request.form.get("code", ""))
            if schritt is None:
                time.sleep(1)
                flash("Der Code stimmt nicht. Prüf, ob die Uhrzeit am Handy stimmt, und nimm den aktuellen Code.",
                      "fehler")
            else:
                codes = zweifaktor.neue_wiederherstellungscodes()
                version = me["passwort_version"] + 1
                con = verbindung()
                con.execute("UPDATE nutzer SET otp_geheimnis = ?, otp_seit = ?, otp_schritt = ?, otp_codes = ?, "
                            "otp_fehler = 0, otp_sperre = NULL, passwort_version = ? WHERE id = ?",
                            (neu["geheimnis"], jetzt(), schritt, json.dumps([zweifaktor.code_hash(c) for c in codes]),
                             version, me["id"]))
                sitzung.alle_beenden(me["id"], ausser_eigener=True)
                protokolliere("Zwei-Faktor-Anmeldung eingeschaltet", me["benutzername"])
                con.commit()
                session.pop("zf_neu", None)
                session["pw_v"] = version
                return _codes_anzeigen(codes, True)
    adresse = zweifaktor.otpauth_adresse(neu["geheimnis"], me["benutzername"], _otp_aussteller())
    return render_template("zwei_faktor.html", qr=zweifaktor.qr_svg(adresse),
                           geheimnis=zweifaktor.geheimnis_lesbar(neu["geheimnis"]), aussteller=_otp_aussteller())


@bp.route("/profil/zwei-faktor/aendern", methods=["POST"])
def zwei_faktor_aendern():
    """Ausschalten oder neue Wiederherstellungscodes – beides nur mit Passwort und gültigem Code."""
    me = ich()
    ziel = url_for("rk.profil") + "#zwei-faktor"
    if not otp_aktiv(me):
        return redirect(ziel)
    aktion = request.form.get("aktion")
    con = verbindung()
    gesperrt = _otp_gesperrt_bis(me)
    if gesperrt:
        flash(_sperr_text(gesperrt), "fehler")
        return redirect(ziel)
    if not passwort_stimmt(me, request.form.get("passwort", "")):
        time.sleep(1)
        flash("Das Passwort stimmt nicht. Es wurde nichts geändert.", "fehler")
        return redirect(ziel)
    art = _otp_pruefen(me, request.form.get("code", ""))
    con.commit()
    if not art:
        time.sleep(1)
        flash("Der Code stimmt nicht. Es wurde nichts geändert.", "fehler")
        return redirect(ziel)
    if aktion == "aus":
        con.execute(f"UPDATE nutzer SET {OTP_AUS} WHERE id = ?", (me["id"],))
        protokolliere("Zwei-Faktor-Anmeldung ausgeschaltet", me["benutzername"])
        con.commit()
        flash("Zwei-Faktor-Anmeldung ausgeschaltet. Du meldest dich jetzt wieder nur mit dem Passwort an. "
              "Den Eintrag in der Authenticator-App kannst du löschen.", "ok")
        return redirect(ziel)
    codes = zweifaktor.neue_wiederherstellungscodes()
    con.execute("UPDATE nutzer SET otp_codes = ? WHERE id = ?",
                (json.dumps([zweifaktor.code_hash(c) for c in codes]), me["id"]))
    protokolliere("Neue Wiederherstellungscodes erzeugt", me["benutzername"])
    con.commit()
    return _codes_anzeigen(codes, False)


@bp.route("/profil/unterschrift", methods=["POST"])
def unterschrift_hochladen():
    me = ich()
    ziel = url_for("rk.profil") + "#unterschrift"
    datei = request.files.get("datei")
    if not datei or not datei.filename:
        flash("Bitte ein Bild deiner Unterschrift auswählen.", "fehler")
        return redirect(ziel)
    if unterschrift.hochgeladen_am(me["id"]):
        flash("Du hast schon eine Unterschrift hinterlegt. Für eine neue zuerst die Zustimmung zurückziehen "
              "und die bisherige löschen.", "fehler")
        return redirect(ziel)
    if not request.form.get("einverstanden"):
        flash("Bitte bestätige, dass PauschPilot deine Unterschrift auf deine Abrechnungen und Bewirtungsbelege drucken darf.", "fehler")
        return redirect(ziel)
    if Path(datei.filename).suffix.lower() not in unterschrift.ERLAUBT:
        flash("Dieses Dateiformat geht hier nicht. Erlaubt: PNG oder JPG.", "fehler")
        return redirect(ziel)
    try:
        png = unterschrift.aufbereiten(datei.read())
    except ValueError as err:
        flash(f"Die Unterschrift wurde nicht gespeichert: {err}", "fehler")
        return redirect(ziel)
    unterschrift.speichern(me["id"], png)
    protokolliere("Unterschrift hochgeladen", me["benutzername"], {"einverstanden": True})
    verbindung().commit()
    flash("Unterschrift gespeichert. Prüf in der Vorschau unten, ob sie gut aussieht.", "ok")
    return redirect(ziel)


@bp.route("/profil/unterschrift/loeschen", methods=["POST"])
def unterschrift_loeschen():
    me = ich()
    if unterschrift.hochgeladen_am(me["id"]):
        unterschrift.loeschen(me["id"])
        protokolliere("Unterschrift gelöscht", me["benutzername"], {"zustimmung": "zurückgezogen"})
        verbindung().commit()
        flash("Zustimmung zurückgezogen und Unterschrift gelöscht. Bereits erstellte Abrechnungen behalten sie.", "ok")
    return redirect(url_for("rk.profil") + "#unterschrift")


@bp.route("/profil/unterschrift.png")
def unterschrift_bild():
    """Nur die eigene Unterschrift – andere sieht niemand, sie steht nur auf den Abrechnungen."""
    daten = unterschrift.laden(ich()["id"])
    if daten is None:
        abort(404)
    antwort = Response(daten, mimetype="image/png")
    antwort.headers["Cache-Control"] = "no-store"
    antwort.headers["Content-Security-Policy"] = "default-src 'none'"
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    return antwort


@bp.route("/ueber")
def ueber():
    komponenten = lizenzen.komponenten(app=current_app.config.get("LOKAL_APP", False))  # Windows-App: mit Fenster
    return render_template("ueber.html", komponenten=komponenten, eigene=lizenzen.eigene_lizenz(),
                           umgebung=lizenzen.laufzeit())


def _eigene_adresse(wert: str) -> str | None:
    """Nur Pfade dieser App (z. B. /abrechnung/3/pdf?x=1) – keine fremden Server, keine Tricks wie //, \\ oder :."""
    wert = (wert or "").strip()
    if not wert.startswith("/") or wert.startswith("//") or "\\" in wert or any(ord(z) < 32 for z in wert):
        return None
    pfad = wert.split("?", 1)[0]
    if ":" in pfad or pfad.rstrip("/") == url_for("rk.ansicht").rstrip("/"):
        return None
    return wert


@bp.route("/ansicht")
def ansicht():
    """PDFs, Fotos und Downloads in der App auf dem Home-Bildschirm von iPhone und iPad: Dort öffnet iOS sie sonst im
    App-Fenster ohne „Zurück“ (und eingebettet nur die erste Seite). Die Seite holt die Datei selbst (dieselben Rechte wie der
    Link), zeigt PDFs mit pdf.js und bietet „Zurück“ sowie „Teilen / Sichern“. app.js leitet nur in der App hierher."""
    quelle = _eigene_adresse(request.args.get("quelle", ""))
    if quelle is None:
        abort(404)
    zurueck = _eigene_adresse(request.args.get("zurueck", "")) or url_for("rk.uebersicht")
    antwort = make_response(render_template("ansicht.html", quelle=quelle, zurueck=zurueck))
    # pdf.js entschlüsselt manche Bildformate und Farbprofile mit WebAssembly (im Worker) – wie bei der Texterkennung
    antwort.headers["Content-Security-Policy"] = schutz.CSP_TEXTERKENNUNG
    antwort.headers["Cache-Control"] = "no-store"
    return antwort


@bp.route("/hilfe")
def hilfe():
    """Hilfe zu allen Bereichen, zugeschnitten auf die Rolle; Beträge aus den hinterlegten Pauschalen."""
    e = einstellungen()
    jahr = date.today().year
    p = lade_pauschalen()
    try:
        satz = p.get(jahr, INLAND)
    except ValueError:
        satz = None
    return render_template("hilfe.html", satz=satz, jahr=satz.jahr if satz else jahr, km=km_satz_cent(e),
                           auslaender=max(len(p.laender(jahr, zuordnungen=False)) - 1, 0), e=e,
                           kuerzung_f=round(satz.voll * 0.2) if satz else 0,
                           kuerzung_ma=round(satz.voll * 0.4) if satz else 0)


# ---------------------------------------------------------------- Pauschalen
@bp.route("/pauschalen", methods=["GET", "POST"])
@nur_unternehmer
def pauschalen():
    con = verbindung()
    jahre = [z[0] for z in con.execute("SELECT DISTINCT jahr FROM pauschalen ORDER BY jahr DESC")]
    jahr = request.values.get("jahr", type=int) or (jahre[0] if jahre else date.today().year)
    if request.method == "POST":
        f = request.form
        zeilen, fehler = [], []
        for i, land in enumerate(f.getlist("land")):
            if not land.strip() or str(i) in f.getlist("loeschen"):
                continue
            try:
                betraege = pauschalen_betraege(f.getlist("voll")[i], f.getlist("teil")[i], f.getlist("nacht")[i])
                zeilen.append((jahr, land.strip(), f.getlist("ort")[i].strip(), *betraege,
                               f.getlist("hinweis")[i].strip(), i))
            except IndexError:
                fehler.append(f"Zeile „{land.strip()}“ ist unvollständig.")
            except ValueError as err:
                fehler.append(f"Zeile „{land.strip()}“: {err}")
        if not any(z[1] == INLAND and not z[2] for z in zeilen):
            fehler.append(f"Die Zeile „{INLAND}“ (Inland) muss erhalten bleiben.")
        if fehler:  # nichts speichern – sonst ginge die fehlerhafte Zeile verloren
            for text in fehler[:5]:
                flash(text, "fehler")
            flash(f"Die Pauschalen {jahr} wurden nicht gespeichert. Bitte korrigieren und erneut speichern.", "fehler")
            return redirect(url_for("rk.pauschalen", jahr=jahr))
        con.execute("DELETE FROM pauschalen WHERE jahr = ?", (jahr,))
        con.executemany("INSERT OR REPLACE INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", zeilen)
        protokolliere("Pauschalen geändert", str(jahr), {"zeilen": len(zeilen)})
        con.commit()
        flash(f"Pauschalen {jahr} gespeichert ({len(zeilen)} Zeilen).", "ok")
        return redirect(url_for("rk.pauschalen", jahr=jahr))
    zeilen = [dict(z) for z in con.execute(
        "SELECT * FROM pauschalen WHERE jahr = ? ORDER BY land != 'Deutschland', sortierung, land, ort", (jahr,))]
    return render_template("pauschalen.html", jahr=jahr, jahre=jahre, zeilen=zeilen, bmf=MITGELIEFERT.get(jahr),
                           abweichung=abweichung_von_mitgeliefert(con, jahr))


@bp.route("/pauschalen/mitgeliefert", methods=["POST"])
@nur_unternehmer
def pauschalen_mitgeliefert():
    """Setzt für ein Jahr die mitgelieferten Sätze des BMF ein (ersetzt die eigene Tabelle dieses Jahres)."""
    con = verbindung()
    jahr = request.form.get("jahr", type=int)
    if jahr not in MITGELIEFERT:
        flash("Für dieses Jahr sind keine Sätze mitgeliefert.", "fehler")
        return redirect(url_for("rk.pauschalen", jahr=jahr))
    try:
        n = pauschalen_aus_csv(con, jahr, mitgelieferte_csv(jahr))
    except (OSError, ValueError, csv.Error) as err:
        flash(f"Die mitgelieferten Sätze {jahr} ließen sich nicht einsetzen, es wurde nichts geändert. {err}", "fehler")
        return redirect(url_for("rk.pauschalen", jahr=jahr))
    protokolliere("Pauschalen mitgeliefert", str(jahr), {"zeilen": n, "bmf_schreiben": MITGELIEFERT[jahr],
                                                         "ersetzt": "eigene Tabelle, auf Wunsch"})
    con.commit()
    flash(f"Die mitgelieferten Sätze {jahr} (BMF-Schreiben vom {MITGELIEFERT[jahr]}) sind eingesetzt – {n} Zeilen.", "ok")
    return redirect(url_for("rk.pauschalen", jahr=jahr))


@bp.route("/pauschalen/neues-jahr", methods=["POST"])
@nur_unternehmer
def pauschalen_neues_jahr():
    con = verbindung()
    quelle = request.form.get("quelle", type=int)
    ziel = request.form.get("ziel", type=int)
    if not quelle or not ziel or ziel < 2000 or ziel > 2100:
        flash("Bitte ein gültiges Jahr angeben.", "fehler")
        return redirect(url_for("rk.pauschalen"))
    if con.execute("SELECT 1 FROM pauschalen WHERE jahr = ?", (ziel,)).fetchone():
        flash(f"Für {ziel} gibt es schon Pauschalen.", "fehler")
        return redirect(url_for("rk.pauschalen", jahr=ziel))
    con.execute("INSERT INTO pauschalen (jahr, land, ort, voll, teil, nacht, hinweis, sortierung) "
                "SELECT ?, land, ort, voll, teil, nacht, hinweis, sortierung FROM pauschalen WHERE jahr = ?",
                (ziel, quelle))
    protokolliere("Pauschalen-Jahr angelegt", str(ziel), {"kopie_von": quelle})
    con.commit()
    flash(f"Pauschalen {ziel} als Kopie von {quelle} angelegt. Bitte mit dem neuen BMF-Schreiben abgleichen.", "ok")
    return redirect(url_for("rk.pauschalen", jahr=ziel))


@bp.route("/pauschalen/import", methods=["POST"])
@nur_unternehmer
def pauschalen_import():
    con = verbindung()
    jahr = request.form.get("jahr", type=int)
    datei = request.files.get("datei")
    text = ""
    if datei and datei.filename:
        roh = datei.read()
        for kodierung in ("utf-8-sig", "cp1252"):
            try:
                text = roh.decode(kodierung)
                break
            except UnicodeDecodeError:
                continue
    if not jahr or not text:
        flash("Bitte Jahr und CSV-Datei angeben.", "fehler")
        return redirect(url_for("rk.pauschalen", jahr=jahr))
    if not 2000 <= jahr <= 2100:
        flash("Bitte ein gültiges Jahr angeben.", "fehler")
        return redirect(url_for("rk.pauschalen"))
    try:
        n = pauschalen_aus_csv(con, jahr, text)
    except (ValueError, IndexError, csv.Error) as err:
        flash(f"Import fehlgeschlagen, es wurde nichts geändert. {err}", "fehler")
        return redirect(url_for("rk.pauschalen", jahr=jahr))
    protokolliere("Pauschalen importiert", str(jahr), {"zeilen": n})
    con.commit()
    flash(f"{n} Zeilen für {jahr} importiert.", "ok")
    return redirect(url_for("rk.pauschalen", jahr=jahr))


@bp.route("/pauschalen/export")
@nur_unternehmer
def pauschalen_export():
    con = verbindung()
    jahr = request.args.get("jahr", type=int)

    def f(x):
        return f"{x:g}".replace(".", ",")

    # Semikolon wie bei Excel in Deutschland; Felder mit „;“ oder Anführungszeichen werden in Anführungszeichen
    # gesetzt, damit der Import sie wieder richtig liest. Das BOM am Anfang sorgt dafür, dass Excel die Umlaute erkennt.
    puffer = io.StringIO()
    schreiber = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    schreiber.writerow(CSV_SPALTEN)
    for z in con.execute("SELECT * FROM pauschalen WHERE jahr = ? ORDER BY land != 'Deutschland', sortierung, land, ort",
                         (jahr,)):
        schreiber.writerow([z["land"], z["ort"], f(z["voll"]), f(z["teil"]), f(z["nacht"]), z["hinweis"] or ""])
    return Response(puffer.getvalue().encode("utf-8-sig"), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=Pauschalen_{jahr}.csv"})


# ---------------------------------------------------------------- Sicherung
def _anmeldung_zeile(p: dict) -> dict:
    """Eine Zeile der Liste „Anmeldungen“: wer, was, auf welchem Weg und von welcher Adresse."""
    try:
        d = json.loads(p.get("details") or "{}")
    except ValueError:
        d = {}
    d = d if isinstance(d, dict) else {}
    if p["aktion"] == ANMELDUNG:
        ergebnis = "angemeldet"
    elif p["aktion"] == FEHLVERSUCH:
        ergebnis = f"fehlgeschlagen: {d.get('grund', '')}".rstrip(": ")
    else:
        ergebnis = p["aktion"]
    wer = p["objekt"] or d.get("microsoft") or "(unbekannter Benutzername)"
    return {"zeit": p["zeit"], "wer": wer, "ergebnis": ergebnis, "fehler": p["aktion"] != ANMELDUNG,
            "weg": d.get("weg", ""), "adresse": d.get("adresse", "")}


@bp.route("/sicherung", endpoint="sicherung")
@nur_unternehmer
def sicherung_seite():
    con = verbindung()
    platz = ", ".join("?" * len(ANMELDE_AKTIONEN))
    protokoll = [dict(z) for z in con.execute(
        f"SELECT * FROM protokoll WHERE aktion NOT IN ({platz}) ORDER BY id DESC LIMIT 200", ANMELDE_AKTIONEN)]
    anmeldungen = [_anmeldung_zeile(dict(z)) for z in con.execute(
        f"SELECT * FROM protokoll WHERE aktion IN ({platz}) ORDER BY id DESC LIMIT 100", ANMELDE_AKTIONEN)]
    anzahl = con.execute("SELECT COUNT(*) FROM reisen").fetchone()[0]
    groesse = sicherung.groesse()
    return render_template("sicherung.html", protokoll=protokoll, anmeldungen=anmeldungen, anzahl=anzahl,
                           ordner=str(datenordner()),
                           groesse=("etwa " if groesse >= sicherung.MB else "") + sicherung.groesse_text(groesse),
                           grenze=sicherung.groesse_text(sicherung.MAX_UPLOAD),
                           knapp=groesse > sicherung.MAX_UPLOAD * 0.8)


@bp.route("/sicherung/herunterladen")
@nur_unternehmer
def sicherung_herunterladen():
    datei = tempfile.TemporaryFile()  # nicht im Arbeitsspeicher – Sicherungen können groß werden
    sicherung.schreiben(datei)
    datei.seek(0)
    return send_file(datei, mimetype="application/zip", as_attachment=True,
                     download_name=f"PauschPilot_Sicherung_{datetime.now():%Y-%m-%d_%H%M}.zip")


@bp.route("/sicherung/wiederherstellen", methods=["POST"])
@nur_unternehmer
def sicherung_wiederherstellen():
    datei = request.files.get("datei")
    if not datei or not datei.filename:
        flash("Bitte eine Sicherungsdatei auswählen.", "fehler")
        return redirect(url_for("rk.sicherung"))
    try:
        bericht = sicherung.wiederherstellen(datei.stream, datei.filename)
    except sicherung.Abgelehnt as grund:
        flash(f"Wiederherstellen nicht möglich: {grund} Am bisherigen Stand hat sich nichts geändert.", "fehler")
        return redirect(url_for("rk.sicherung"))
    except sicherung.Fehlgeschlagen:
        flash("Beim Einspielen ist ein Fehler aufgetreten, und der bisherige Stand ließ sich nicht vollständig "
              "zurückholen. Im Datenordner liegt die Kopie vor_wiederherstellung_… mit dem Stand davor – spiel sie "
              "hier wieder ein.", "fehler")
        return redirect(url_for("rk.sicherung"))
    session.clear()  # neuer Schlüssel: alle sind abgemeldet, auch du
    zusatz = f" {bericht['uebersprungen']} unbekannte Einträge der ZIP-Datei wurden übersprungen." \
        if bericht["uebersprungen"] else ""
    reisen, abrechnungen, belege = bericht["reisen"], bericht["abrechnungen"], bericht.get("bewirtungen", 0)
    flash(f"Sicherung eingespielt: {reisen} {'Reise' if reisen == 1 else 'Reisen'}, {abrechnungen} "
          f"{'Abrechnung' if abrechnungen == 1 else 'Abrechnungen'}"
          + (f", {belege} {'Bewirtungsbeleg' if belege == 1 else 'Bewirtungsbelege'}" if belege else "") + ". "
          f"Aus Sicherheitsgründen sind jetzt alle abgemeldet – bitte melde dich neu an. Aktive Unternehmer-Konten: "
          f"{', '.join(bericht['unternehmer'])} – prüfe, ob du alle kennst. Der vorherige Stand liegt als "
          f"{bericht['kopie']} im Datenordner.{zusatz}", "ok")
    return redirect(url_for("rk.anmelden"))
