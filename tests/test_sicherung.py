"""Sicherung und Wiederherstellung: Inhalt prüfen, Dateipfade begrenzen, erst vorbereiten und dann austauschen
(mit Rückweg), eigene Grenze für große Sicherungen, neuer Schlüssel danach."""
import io
import json
import os
import sqlite3
import stat
import zipfile
from pathlib import Path

import pytest
from PIL import Image as Bild
from reportlab.lib.units import mm

from conftest import START
from rk import create_app, pdf, sicherung
from test_app import admin_einrichten, als, anmelden, db, mitarbeiter_anlegen, reise


def daten(app) -> Path:
    return Path(app.config["DATEN"])


def einspielen(client, inhalt: bytes, name="sicherung.zip", **mehr):
    return client.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(inhalt), name)},
                       content_type="multipart/form-data", **mehr)


def meldung(client, antwort) -> str:
    """Seite nach der Weiterleitung, mit der Meldung oben."""
    return client.get(antwort.location).get_data(as_text=True)


def veraendert(app, tmp_path, admin, sql: str = "", zusatz: dict | None = None, ohne_db=False) -> bytes:
    """Eine echte Sicherung herunterladen, ihre Datenbank mit `sql` verändern und neu packen."""
    original = zipfile.ZipFile(io.BytesIO(admin.get("/sicherung/herunterladen").data))
    pfad = tmp_path / "manipuliert.sqlite"
    pfad.write_bytes(original.read("reisekosten.sqlite"))
    if sql:
        con = sqlite3.connect(pfad)
        con.executescript(sql)
        con.commit()
        con.close()
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        if not ohne_db:
            z.write(pfad, "reisekosten.sqlite")
        for name in original.namelist():
            if name != "reisekosten.sqlite":
                z.writestr(name, original.read(name))
        for name, inhalt in (zusatz or {}).items():
            z.writestr(name, inhalt)
    return puffer.getvalue()


def stand(app) -> tuple:
    con = db(app)
    try:
        return (con.execute("SELECT COUNT(*) FROM nutzer").fetchone()[0],
                con.execute("SELECT COUNT(*) FROM reisen").fetchone()[0],
                con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone()[0])
    finally:
        con.close()


def nichts_geaendert(app, admin, vorher, antwort, text):
    seite = meldung(admin, antwort)
    assert antwort.location.endswith("/sicherung"), antwort.location
    assert text in seite and "Am bisherigen Stand hat sich nichts geändert" in seite, seite
    assert stand(app) == vorher
    assert admin.get("/").status_code == 200                       # weiter angemeldet
    assert not list(daten(app).glob("vor_wiederherstellung_*.zip"))
    assert not list(daten(app).glob(".wiederherstellung-*"))
    assert app.extensions["pauschpilot_betrieb"].aktiv == 0
    assert not app.extensions["pauschpilot_betrieb"].wartung


def test_rundlauf_meldet_alle_ab_und_erneuert_den_schluessel(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, ziel="Dresden")
    zip_daten = admin.get("/sicherung/herunterladen").data
    reise(admin, ziel="Nach der Sicherung")
    schluessel = (daten(app) / ".geheimschluessel").read_bytes()

    r = einspielen(admin, zip_daten)
    assert r.status_code == 302 and r.location.startswith("/anmelden")
    seite = meldung(admin, r)
    assert "Sicherung eingespielt: 1 Reise, 0 Abrechnungen." in seite and "Aktive Unternehmer-Konten: admin" in seite
    assert "bitte melde dich neu an" in seite and "vor_wiederherstellung_" in seite

    neu = (daten(app) / ".geheimschluessel").read_bytes()
    assert neu != schluessel and len(neu) == 32 and app.secret_key == neu
    # Alte Anmeldungen gelten nicht mehr – auch nicht, wenn später eine Person dieselbe Nummer bekommt (Review A5 c)
    assert admin.get("/").status_code == 302 and erika.get("/").status_code == 302
    con = db(app)
    assert [z[0] for z in con.execute("SELECT ziel FROM reisen")] == ["Dresden"]
    eintrag = con.execute("SELECT nutzer, objekt, details FROM protokoll WHERE aktion = 'Sicherung wiederhergestellt'"
                          ).fetchone()
    assert eintrag["nutzer"] == "admin" and eintrag["objekt"] == "sicherung.zip"
    assert json.loads(eintrag["details"])["aktive_unternehmer"] == ["admin"]
    kopie = list(daten(app).glob("vor_wiederherstellung_*.zip"))
    assert len(kopie) == 1 and "reisekosten.sqlite" in zipfile.ZipFile(kopie[0]).namelist()
    assert not list(daten(app).glob(".wiederherstellung-*"))
    assert app.extensions["pauschpilot_betrieb"].aktiv == 0
    # Neu anmelden geht
    c = app.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    assert c.get("/").status_code == 200


@pytest.mark.parametrize("sql, text", [
    # Das Beispiel aus dem Review: legt bei jedem Passwortwechsel ein Unternehmer-Konto an
    ("CREATE TRIGGER t AFTER UPDATE OF passwort_hash ON nutzer BEGIN "
     "INSERT INTO nutzer (benutzername, rolle, aktiv) VALUES ('eindringling', 'unternehmer', 1); END;", "Trigger"),
    ("CREATE VIEW v AS SELECT * FROM nutzer;", "Trigger"),
    ("ALTER TABLE reisen ADD COLUMN x INTEGER GENERATED ALWAYS AS (1) VIRTUAL;", "berechnete Felder"),
    ("UPDATE nutzer SET aktiv = 0 WHERE rolle = 'unternehmer';", "kein aktives Unternehmer-Konto"),
    ("UPDATE abrechnungen SET pdf = '../.geheimschluessel';", "ungültige Dateinamen"),
    ("UPDATE abrechnungen SET pdf_storno = '/etc/x.pdf';", "ungültige Dateinamen"),
])
def test_manipulierte_sicherung_wird_abgelehnt(app, tmp_path, sql, text):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    vorher = stand(app)
    nichts_geaendert(app, admin, vorher, einspielen(admin, veraendert(app, tmp_path, admin, sql)), text)


def test_unpassende_datenbank_wird_abgelehnt_und_alles_laeuft_weiter(app, tmp_path):
    """Review C1: Früher war die laufende Datenbank dann schon ersetzt und leer."""
    admin = admin_einrichten(app)
    vorher = stand(app)
    pfad = tmp_path / "halb.sqlite"
    con = sqlite3.connect(pfad)
    con.execute("CREATE TABLE reisen (id INTEGER PRIMARY KEY, nr TEXT, beginn TEXT)")  # ohne „ende“
    con.close()
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.write(pfad, "reisekosten.sqlite")
    nichts_geaendert(app, admin, vorher, einspielen(admin, puffer.getvalue()), "passt nicht zu PauschPilot")
    assert [z[0] for z in db(app).execute("PRAGMA integrity_check")] == ["ok"]


def test_kaputte_oder_falsche_datei(app, tmp_path):
    admin = admin_einrichten(app)
    vorher = stand(app)
    nichts_geaendert(app, admin, vorher, einspielen(admin, b"keine zip"), "keine gültige ZIP-Datei")
    nichts_geaendert(app, admin, vorher, einspielen(admin, veraendert(app, tmp_path, admin, ohne_db=True)),
                     "In der Datei fehlt reisekosten.sqlite")
    nichts_geaendert(app, admin, vorher, einspielen(admin, b"SQLite format 3\0" + b"x" * 5000, name="s.zip"),
                     "keine gültige ZIP-Datei")
    # Prüfsumme eines späteren Eintrags stimmt nicht
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_STORED) as z:
        z.writestr("reisekosten.sqlite", zipfile.ZipFile(io.BytesIO(admin.get("/sicherung/herunterladen").data))
                   .read("reisekosten.sqlite"))
        z.writestr("abrechnungen/RKA-2026-001_Reisekostenabrechnung.pdf", b"%PDF-" + b"A" * 1000)
    roh = bytearray(puffer.getvalue())
    stelle = roh.index(b"%PDF-") + 500
    roh[stelle] ^= 0xFF
    nichts_geaendert(app, admin, vorher, einspielen(admin, bytes(roh)), "Die ZIP-Datei ist beschädigt")
    # Datenbank selbst kaputt
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.writestr("reisekosten.sqlite", b"kaputt" * 100)
    nichts_geaendert(app, admin, vorher, einspielen(admin, puffer.getvalue()),
                     "Die Datenbank in der Sicherung ist beschädigt oder passt nicht")


def test_fremde_tabellen_und_eintraege_fallen_weg(app, tmp_path):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    inhalt = veraendert(app, tmp_path, admin, "CREATE TABLE fremd (x); CREATE INDEX idx_fremd ON reisen(ziel);",
                        zusatz={"abrechnungen/../../boese.pdf": b"x", "abrechnungen/unter/datei.pdf": b"x",
                                "logo/../boese.png": b"x", "/etc/boese.csv": b"x", "logo/kopf.exe": b"x"})
    r = einspielen(admin, inhalt)
    assert r.location.startswith("/anmelden")
    assert "5 unbekannte Einträge der ZIP-Datei wurden übersprungen" in meldung(admin, r)
    con = db(app)
    namen = {z[0] for z in con.execute("SELECT name FROM sqlite_master")}
    assert "fremd" not in namen and "idx_fremd" not in namen
    details = json.loads(con.execute("SELECT details FROM protokoll WHERE aktion = 'Sicherung wiederhergestellt'")
                         .fetchone()[0])
    assert set(details["entfernt"]) == {"fremd", "idx_fremd"} and details["uebersprungen"] == 5
    alle = {p.name for p in daten(app).parent.rglob("*")}
    assert "boese.pdf" not in alle and "boese.png" not in alle and "datei.pdf" not in alle
    # Die Abrechnung samt PDF ist wieder da
    c = app.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    assert c.get(f"/abrechnung/{aid}/pdf").mimetype == "application/pdf"


def test_dateinamen_aus_der_datenbank_bleiben_im_ordner(app):
    """Review A5 b: Ein Name wie ../.geheimschluessel darf weder gelesen noch als Ziel genutzt werden."""
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    con = db(app)
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    for wert in ("../.geheimschluessel", "../reisekosten.sqlite", "/etc/passwd", "..\\x.pdf"):
        con.execute("UPDATE abrechnungen SET pdf = ?, csv = ?", (wert, wert))
        con.commit()
        for art in ("pdf", "original", "csv", "zip"):
            assert admin.get(f"/abrechnung/{aid}/{art}").status_code == 404, (wert, art)
    # Storno-PDF an einem fremden Ort anlegen geht nicht
    ziel = daten(app).parent / "angelegt.pdf"
    con.execute("UPDATE abrechnungen SET pdf = 'RKA-2026-001_Reisekostenabrechnung.pdf', status = 'storniert', "
                "pdf_storno = ?", (str(ziel),))
    con.commit()
    assert admin.get(f"/abrechnung/{aid}/pdf").status_code == 404
    assert not ziel.exists()
    con.execute("UPDATE abrechnungen SET pdf_storno = NULL")
    con.commit()
    assert admin.get(f"/abrechnung/{aid}/pdf").mimetype == "application/pdf"  # richtiges Storno-PDF entsteht


def test_grenzen_beim_auspacken(app, tmp_path, monkeypatch):
    """Review A5 d: ausgepackt begrenzt (1 MB Nullen sind gepackt nur ein paar KB)."""
    admin = admin_einrichten(app)
    vorher = stand(app)
    monkeypatch.setattr(sicherung, "MAX_ENTPACKT", 512 * 1024)
    inhalt = veraendert(app, tmp_path, admin, zusatz={"abrechnungen/RKA-2026-009_Reisekostenabrechnung.pdf":
                                                      b"\0" * (1024 * 1024)})
    assert len(inhalt) < 200 * 1024
    nichts_geaendert(app, admin, vorher, einspielen(admin, inhalt), "ausgepackt größer als")
    monkeypatch.setattr(sicherung, "MAX_EINTRAEGE", 3)
    nichts_geaendert(app, admin, vorher, einspielen(admin, veraendert(app, tmp_path, admin, zusatz={
        f"abrechnungen/RKA-2026-00{i}.pdf": b"x" for i in range(5)})), "ungewöhnlich viele Einträge")


def test_zu_wenig_platz(app, tmp_path, monkeypatch):
    admin = admin_einrichten(app)
    vorher = stand(app)
    monkeypatch.setattr(sicherung.shutil, "disk_usage", lambda _p: type("Platz", (), {"free": 1024})())
    nichts_geaendert(app, admin, vorher, einspielen(admin, veraendert(app, tmp_path, admin)), "zu wenig Platz frei")


def test_eigene_grenze_fuer_grosse_sicherungen(app, tmp_path, monkeypatch):
    """Review C2: Die allgemeine Grenze gilt nicht für das Einspielen; zu groß gibt eine deutsche Meldung."""
    admin = admin_einrichten(app)
    inhalt = veraendert(app, tmp_path, admin)
    app.config["MAX_CONTENT_LENGTH"] = len(inhalt) // 2
    r = admin.post("/profil", data={"name": "x" * len(inhalt)})
    assert r.status_code == 413 and "Datei zu groß" in r.get_data(as_text=True)
    assert einspielen(admin, inhalt).location.startswith("/anmelden")
    admin = app.test_client()
    anmelden(admin, "admin", "admin-geheim-1")
    monkeypatch.setattr(sicherung, "MAX_UPLOAD", len(inhalt) // 2)
    r = einspielen(admin, inhalt)
    assert r.status_code == 413 and "Eine Sicherung darf beim Einspielen höchstens" in r.get_data(as_text=True)


def test_hohe_grenze_nur_fuer_angemeldete_unternehmer(app, tmp_path):
    """Durchsicht 1.20.0, Befund 2: Ohne Anmeldung – und für alle außer Unternehmern – gilt auch beim Einspielen die
    allgemeine Grenze. Sonst nähme PauschPilot von jedem bis zu 1 GB an, bevor es die Anfrage ablehnt."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    inhalt = veraendert(app, tmp_path, admin)
    vorher = stand(app)
    app.config["MAX_CONTENT_LENGTH"] = len(inhalt) // 2
    fremd = app.test_client()
    fremd.get("/anmelden")  # hat damit eine Sitzung mit Prüfzeichen, ist aber nicht angemeldet
    for client in (fremd, erika):
        r = einspielen(client, inhalt)
        assert r.status_code == 413 and "Eine Sicherung darf" not in r.get_data(as_text=True)
    ohne_sitzung = app.test_client()  # ganz ohne Sitzung: abgelehnt, ohne die Datei zu lesen
    r = ohne_sitzung.post("/sicherung/wiederherstellen", data={"datei": (io.BytesIO(inhalt), "s.zip")},
                          content_type="multipart/form-data", ohne_pruefzeichen=True)
    assert r.status_code == 400
    assert stand(app) == vorher
    assert einspielen(admin, inhalt).location.startswith("/anmelden")  # der Unternehmer spielt weiterhin ein


def test_sicherungsseite_zeigt_groesse(app, monkeypatch):
    admin = admin_einrichten(app)
    seite = admin.get("/sicherung").get_data(as_text=True)
    assert "Sie ist zurzeit unter 1 MB groß" in seite and "(bis 1 GB)" in seite and "bald zu groß" not in seite
    monkeypatch.setattr(sicherung, "MAX_UPLOAD", 1000)
    assert "bald zu groß" in admin.get("/sicherung").get_data(as_text=True)
    assert sicherung.groesse_text(5 * sicherung.MB) == "5 MB"
    assert sicherung.groesse_text(1536 * sicherung.MB) == "1,5 GB"


def test_waehrend_der_wiederherstellung_wartet_alles(app, tmp_path, monkeypatch):
    admin = admin_einrichten(app)
    betrieb = app.extensions["pauschpilot_betrieb"]
    betrieb.wartung = True
    try:
        r = admin.get("/")
        assert r.status_code == 503 and "Einen Moment bitte" in r.get_data(as_text=True)
        assert r.headers["Retry-After"] == "60"
        assert admin.get("/health").status_code == 200
        r = admin.post("/api/berechnen", data={})
        assert r.status_code == 503 and r.is_json
    finally:
        betrieb.wartung = False
    assert betrieb.aktiv == 0
    # Läuft gerade eine andere Anfrage, wartet die Wiederherstellung – und gibt nach der Wartezeit auf
    vorher = stand(app)
    inhalt = veraendert(app, tmp_path, admin)
    monkeypatch.setattr(sicherung, "WARTEN_SEKUNDEN", 0.2)
    betrieb.aktiv += 1
    try:
        nichts_geaendert_r = einspielen(admin, inhalt)
    finally:
        betrieb.aktiv -= 1
    nichts_geaendert(app, admin, vorher, nichts_geaendert_r, "noch mit anderen Anfragen beschäftigt")


def test_fehler_beim_austausch_holt_den_alten_stand_zurueck(app, tmp_path, monkeypatch):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    inhalt = veraendert(app, tmp_path, admin)
    reise(admin, ziel="Nach der Sicherung", tag="2026-05-04")
    vorher = stand(app)
    pdfs = sorted(p.name for p in (daten(app) / "abrechnungen").iterdir())
    schluessel = (daten(app) / ".geheimschluessel").read_bytes()
    echt = os.replace

    def ersetzen(quelle, ziel):
        if Path(quelle).name == "reisekosten.sqlite" and Path(quelle).parent.name == "neu":
            raise OSError("Platte voll")
        return echt(quelle, ziel)

    monkeypatch.setattr(sicherung.os, "replace", ersetzen)
    r = einspielen(admin, inhalt)
    assert "der bisherige Stand wurde zurückgeholt" in meldung(admin, r)
    assert stand(app) == vorher and sorted(p.name for p in (daten(app) / "abrechnungen").iterdir()) == pdfs
    assert db(app).execute("SELECT COUNT(*) FROM reisen WHERE ziel = 'Nach der Sicherung'").fetchone()[0] == 1
    assert (daten(app) / ".geheimschluessel").read_bytes() == schluessel
    assert admin.get("/").status_code == 200
    assert not list(daten(app).glob(".wiederherstellung-*"))


def test_unterbrochene_wiederherstellung_beim_start(app):
    admin_einrichten(app)
    ordner = daten(app)
    arbeit = ordner / ".wiederherstellung-abc"
    (arbeit / "alt").mkdir(parents=True)
    os.replace(ordner / "reisekosten.sqlite", arbeit / "alt" / "reisekosten.sqlite")
    (ordner / ".wiederherstellung-leer").mkdir()
    neu = create_app(str(ordner))
    assert (ordner / "reisekosten.sqlite").exists()
    assert not arbeit.exists() and not (ordner / ".wiederherstellung-leer").exists()
    c = neu.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    assert c.get("/").status_code == 200


def test_geheimschluessel_leer_oder_zu_kurz(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    ordner = tmp_path / "daten"
    ordner.mkdir()
    (ordner / ".geheimschluessel").write_bytes(b"")
    app = create_app(str(ordner))
    schluessel = (ordner / ".geheimschluessel").read_bytes()
    assert len(schluessel) == 32 and app.secret_key == schluessel
    if os.name == "posix":
        assert stat.S_IMODE((ordner / ".geheimschluessel").stat().st_mode) == 0o600
    assert create_app(str(ordner)).secret_key == schluessel          # bleibt über Neustarts gleich
    assert not (ordner / ".geheimschluessel.neu").exists()
    c = app.test_client()
    assert anmelden(c, "admin", START).status_code == 302


def test_grosses_logo_wird_fuer_das_pdf_verkleinert(tmp_path):
    gross = tmp_path / "pdf.jpg"
    Bild.effect_noise((3000, 630), 60).convert("RGB").save(gross, quality=92)
    klein = tmp_path / "pdf.png"
    Bild.new("RGBA", (400, 84), (11, 33, 70, 255)).save(klein)
    ergebnis = pdf._logo_verkleinert(gross, 62 * mm, 13 * mm)
    assert isinstance(ergebnis, io.BytesIO)
    with Bild.open(ergebnis) as b:
        assert b.format == "JPEG" and b.width == 732
    assert pdf._logo_verkleinert(klein, 62 * mm, 13 * mm) == str(klein)    # klein genug: unverändert
    assert pdf._logo(gross) is not None and pdf._logo(tmp_path / "fehlt.png") is None
