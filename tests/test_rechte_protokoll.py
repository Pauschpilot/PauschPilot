"""Rechte und Protokoll (Review E und D2).

- Anmeldungen stehen im Protokoll – erfolgreich und fehlgeschlagen, mit Weg und Adresse – und auf der Seite
  „Sicherung und Protokoll“ in einer eigenen Liste. Unbekannte Benutzernamen werden nicht gespeichert.
  Nach 12 Monaten werden Anmeldungen gelöscht, Änderungen nie.
- Wer freigegeben oder storniert hat, steht mit dem Benutzernamen im Verlauf: Solche Benutzer lassen sich nicht
  löschen, und der Benutzername eines gelöschten Benutzers wird nicht neu vergeben.
- Die Assistenz sieht bei einer stornierten Reise keine Nummern fremder Entwürfe (Kopien).
"""
import json
from datetime import datetime, timedelta

from rk import create_app, db as rkdb
from test_app import admin_einrichten, als, anmelden, db, einreichen_und_freigeben, mitarbeiter_anlegen, reise
from test_microsoft import microsoft_anmelden, ms_app  # noqa: F401 – ms_app ist ein Fixture
from test_zweifaktor import einschalten, ohne_wartezeit  # noqa: F401 – ohne_wartezeit gilt automatisch


def anmeldungen(app):
    return [dict(z, details=json.loads(z["details"] or "{}")) for z in db(app).execute(
        "SELECT * FROM protokoll WHERE aktion LIKE 'Anmeldung%' ORDER BY id")]


# ---------------------------------------------------------------- Anmeldungen im Protokoll

def test_erfolgreiche_anmeldungen_mit_weg_und_adresse(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    als(app, "erika")
    eintraege = [(a["aktion"], a["objekt"], a["nutzer"], a["details"]["weg"]) for a in anmeldungen(app)]
    assert eintraege == [("Anmeldung", "admin", "admin", "Startpasswort"),
                         ("Anmeldung", "erika", "erika", "Passwort")]
    assert all(a["details"]["adresse"] for a in anmeldungen(app))


def test_fehlversuche_mit_grund_ohne_unbekannten_namen(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "bert", "Bert Beispiel")
    con = db(app)
    con.execute("UPDATE nutzer SET aktiv = 0 WHERE benutzername = 'bert'")
    con.commit()
    anmelden(app.test_client(), "erika", "falsch-1234")
    anmelden(app.test_client(), "MeinGeheimesPasswort", "egal")
    anmelden(app.test_client(), "bert", "erstes-pw-123")
    fehl = [(a["objekt"], a["nutzer"], a["details"]["grund"]) for a in anmeldungen(app)
            if a["aktion"] == "Anmeldung fehlgeschlagen"]
    assert fehl == [("erika", "system", "Passwort falsch"), ("", "system", "Benutzername unbekannt"),
                    ("bert", "system", "Zugang deaktiviert")]
    alles = " ".join(f"{z['objekt']} {z['details']}" for z in con.execute("SELECT * FROM protokoll"))
    assert "MeinGeheimesPasswort" not in alles


def test_falscher_zwei_faktor_code(app, monkeypatch):
    admin = admin_einrichten(app)
    einschalten(admin, monkeypatch)
    c = app.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    c.post("/anmelden/code", data={"code": "000000"})
    letzter = anmeldungen(app)[-1]
    assert (letzter["aktion"], letzter["objekt"], letzter["details"]["grund"]) == \
        ("Anmeldung fehlgeschlagen", "admin", "Zwei-Faktor-Code falsch")


def test_microsoft_nicht_freigeschaltet(ms_app, monkeypatch):  # noqa: F811
    admin_einrichten(ms_app)
    microsoft_anmelden(ms_app.test_client(), monkeypatch)
    letzter = anmeldungen(ms_app)[-1]
    assert letzter["aktion"] == "Anmeldung fehlgeschlagen" and letzter["objekt"] == ""
    assert letzter["details"]["grund"] == "Microsoft-Konto nicht freigeschaltet"
    assert letzter["details"]["microsoft"] == "erika@muster.de"


def test_sicherungsseite_trennt_anmeldungen_vom_aenderungsprotokoll(app):
    admin = admin_einrichten(app)
    anmelden(app.test_client(), "niemand", "x")
    s = admin.get("/sicherung").get_data(as_text=True)
    aenderungen, liste = s.split('id="anmeldungen"')
    tabelle = aenderungen.split("Änderungsprotokoll", 1)[1].split("<tbody>")[1].split("</tbody>")[0]
    assert "Benutzer angelegt" in tabelle or "Einstellungen" in tabelle  # die Änderungen sind da …
    assert "Anmeldung" not in tabelle                                   # … die Anmeldungen nicht
    assert "angemeldet" in liste and "Startpasswort" in liste
    assert "fehlgeschlagen: Benutzername unbekannt" in liste and "(unbekannter Benutzername)" in liste


def test_anmeldungen_nach_12_monaten_geloescht(app):
    admin_einrichten(app)
    con = db(app)
    alt = (datetime.now() - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%S")
    for aktion in ("Anmeldung", "Anmeldung fehlgeschlagen", "Anmeldung gesperrt (zu viele Fehlversuche)",
                   "Reise angelegt"):
        con.execute("INSERT INTO protokoll (zeit, aktion, objekt, nutzer) VALUES (?, ?, 'alt', 'admin')", (alt, aktion))
    con.commit()
    create_app(app.config["DATEN"])  # Neustart
    alte = sorted(z[0] for z in con.execute("SELECT aktion FROM protokoll WHERE objekt = 'alt'"))
    assert alte == ["Anmeldung gesperrt (zu viele Fehlversuche)", "Reise angelegt"]
    assert con.execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Anmeldung'").fetchone()[0] == 1  # die neue
    assert rkdb.ANMELDUNGEN_AUFBEWAHREN_TAGE == 365


# ---------------------------------------------------------------- Benutzer löschen und Namen neu vergeben

def test_wer_freigegeben_hat_bleibt_erhalten(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistent", rolle="assistenz")
    erika, anna = als(app, "erika"), als(app, "anna")
    reise(erika)
    con = db(app)
    eid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    aid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'anna'").fetchone()[0]
    einreichen_und_freigeben(erika, anna, eid)
    assert con.execute("SELECT freigegeben_von FROM reisen").fetchone()[0] == "anna"
    s = admin.post(f"/benutzer/{aid}/loeschen", follow_redirects=True).get_data(as_text=True)
    assert "auch als Person, die freigegeben oder storniert hat" in s
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE id = ?", (aid,)).fetchone()[0] == 1


def test_geloeschter_benutzername_wird_nicht_neu_vergeben(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin, "bert", "Bert Beispiel")
    con = db(app)
    bid = con.execute("SELECT id FROM nutzer WHERE benutzername = 'bert'").fetchone()[0]
    admin.post(f"/benutzer/{bid}/loeschen")
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE benutzername = 'bert'").fetchone()[0] == 0
    s = mitarbeiter_anlegen(admin, "Bert", "Bert Neu").get_data(as_text=True)
    assert "hatte schon ein früherer Benutzer" in s
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE benutzername = 'bert'").fetchone()[0] == 0
    assert "hatte schon" not in mitarbeiter_anlegen(admin, "bert2", "Bert Neu").get_data(as_text=True)


# ---------------------------------------------------------------- Kopien für die Assistenz

def test_assistenz_sieht_keine_fremden_entwuerfe_als_kopie(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    mitarbeiter_anlegen(admin, "anna", "Anna Assistent", rolle="assistenz")
    erika, anna = als(app, "erika"), als(app, "anna")
    reise(erika, festschreiben="1")
    con = db(app)
    rid = con.execute("SELECT id FROM reisen WHERE nr = 'R-2026-001'").fetchone()[0]
    erika.post(f"/reise/{rid}/stornieren", data={"grund": "falsches Datum"})
    reise(erika, tag="2026-03-11", kopie_von=str(rid))  # Kopie als Entwurf
    assert con.execute("SELECT kopie_von, status FROM reisen WHERE nr = 'R-2026-002'").fetchone()[0] == rid
    assert "R-2026-002" in erika.get(f"/reise/{rid}").get_data(as_text=True)
    assert "R-2026-002" in admin.get(f"/reise/{rid}").get_data(as_text=True)
    s = anna.get(f"/reise/{rid}")
    assert s.status_code == 200 and "R-2026-002" not in s.get_data(as_text=True)
