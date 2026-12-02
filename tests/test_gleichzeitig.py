"""Gleichzeitiges Arbeiten (Review E: Nummernvergabe nicht atomar).

- Zwei gleichzeitige Abrechnungen bekommen verschiedene Nummern; keine überschreibt die Dateien der anderen.
- Ein Doppelklick auf „Abrechnung erstellen“ rechnet die Reisen nur einmal ab.
- Gleichzeitig angelegte Reisen bekommen verschiedene Nummern.
- Dateien einer Abrechnung werden nie überschrieben; scheitert das Schreiben, bleiben keine halben Reste.
- Ein zweiter Storno derselben Abrechnung meldet sich freundlich statt mit einem Fehler.
- Ändern oder Löschen eines Entwurfs und Festschreiben zur selben Zeit: Nach dem Festschreiben ändert sich nichts
  mehr, und eine festgeschriebene Reise verschwindet nicht (Durchsicht 1.20.0, Befund 1).
"""
import json
import threading
import time

import pytest

import rk.pdf
import rk.views
from test_app import admin_einrichten, als, anmelden, db, einreichen_und_freigeben, mitarbeiter_anlegen, reise

MAERZ = {"von": "2026-03-01", "bis": "2026-03-31"}


def admin_client(app):
    """Eine zweite, eigene Anmeldung von admin (wie ein zweiter Browser)."""
    c = app.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    return c


def gleichzeitig(*auftraege):
    """Startet alle Aufträge zur selben Zeit in eigenen Threads und liefert ihre Ergebnisse (oder Fehler)."""
    start = threading.Barrier(len(auftraege))
    ergebnisse = [None] * len(auftraege)

    def laufen(i, auftrag):
        start.wait()
        try:
            ergebnisse[i] = auftrag()
        except Exception as fehler:  # noqa: BLE001 – der Test soll den Fehler sehen, nicht abbrechen
            ergebnisse[i] = fehler
    threads = [threading.Thread(target=laufen, args=(i, a)) for i, a in enumerate(auftraege)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return ergebnisse


@pytest.fixture()
def langsames_pdf(monkeypatch):
    """Das PDF braucht etwas Zeit – so überschneiden sich zwei Anfragen sicher. Inhalt: Name und Nummer."""
    def erzeuge(**angaben):
        time.sleep(0.4)
        return f"%PDF {angaben['reisender']} {angaben['nr']}".encode()
    monkeypatch.setattr(rk.pdf, "erzeuge", erzeuge)


def test_zwei_abrechnungen_gleichzeitig_verschiedene_nummern(app, langsames_pdf):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(admin, ziel="Berlin")
    reise(erika, ziel="Hamburg")
    con = db(app)
    erika_id = con.execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    einreichen_und_freigeben(erika, admin, erika_id)
    zweiter = admin_client(app)
    ergebnisse = gleichzeitig(lambda: admin.post("/abrechnung/erstellen", data=MAERZ),
                              lambda: zweiter.post("/abrechnung/erstellen", data=dict(MAERZ, fuer=str(erika_id))))
    assert all(getattr(r, "status_code", None) == 302 for r in ergebnisse), ergebnisse
    zeilen = con.execute("SELECT a.nr, a.pdf, n.name FROM abrechnungen a JOIN nutzer n ON n.id = a.nutzer_id "
                         "ORDER BY a.nr").fetchall()
    assert [z["nr"] for z in zeilen] == ["RKA-2026-001", "RKA-2026-002"]
    ordner = app.config["DATEN"] + "/abrechnungen/"
    for z in zeilen:  # jede Datei gehört zu ihrer eigenen Abrechnung
        assert open(ordner + z["pdf"], "rb").read().decode() == f"%PDF {z['name']} {z['nr']}"


def test_doppelklick_rechnet_nur_einmal_ab(app, langsames_pdf):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    zweiter = admin_client(app)
    ergebnisse = gleichzeitig(lambda: admin.post("/abrechnung/erstellen", data=MAERZ, follow_redirects=True),
                              lambda: zweiter.post("/abrechnung/erstellen", data=MAERZ, follow_redirects=True))
    texte = [r.get_data(as_text=True) for r in ergebnisse]
    assert sum("Abrechnung RKA-2026-001 erstellt" in t for t in texte) == 1
    assert not any("RKA-2026-002" in t for t in texte)
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM abrechnungen").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM reise_abrechnung").fetchone()[0] == 1


def test_reisen_gleichzeitig_angelegt_verschiedene_nummern(app, monkeypatch):
    admin = admin_einrichten(app)
    zweiter = admin_client(app)
    original = rk.views.protokolliere

    def langsam(aktion, *args, **kwargs):
        if aktion == "Reise angelegt":
            time.sleep(0.4)  # zwischen Nummer und commit – hier würden sich zwei Anfragen überholen
        return original(aktion, *args, **kwargs)
    monkeypatch.setattr(rk.views, "protokolliere", langsam)
    ergebnisse = gleichzeitig(lambda: reise(admin, ziel="Berlin"), lambda: reise(zweiter, ziel="Köln"))
    assert all(getattr(r, "status_code", None) == 302 for r in ergebnisse), ergebnisse
    nummern = sorted(z[0] for z in db(app).execute("SELECT nr FROM reisen"))
    assert nummern == ["R-2026-001", "R-2026-002"]


def test_vorhandene_datei_wird_nicht_ueberschrieben(app):
    """Eine Datei unter der freien Nummer (Rest eines abgebrochenen Versuchs) wird umbenannt, nicht überschrieben."""
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    ordner = app.config["DATEN"] + "/abrechnungen/"
    import os
    os.makedirs(ordner, exist_ok=True)
    with open(ordner + "RKA-2026-001_Reisekostenabrechnung.pdf", "wb") as f:
        f.write(b"alter Rest")
    admin.post("/abrechnung/erstellen", data=MAERZ)
    neu = open(ordner + "RKA-2026-001_Reisekostenabrechnung.pdf", "rb").read()
    assert neu.startswith(b"%PDF") and neu != b"alter Rest"
    reste = [n for n in os.listdir(ordner) if "_unbenutzt_" in n]
    assert len(reste) == 1 and reste[0].endswith(".pdf")
    assert open(ordner + reste[0], "rb").read() == b"alter Rest"


def test_scheitert_das_schreiben_bleiben_keine_reste(app, tmp_path):
    ziel = tmp_path / "ziel"
    ziel.mkdir()
    with app.app_context():
        with pytest.raises(TypeError):
            rk.views._neue_dateien(ziel, {"a.pdf": b"eins", "b.csv": "kein bytes"})
    assert list(ziel.iterdir()) == []


def test_zweiter_storno_meldet_sich_freundlich(app):
    admin = admin_einrichten(app)
    reise(admin, ziel="Berlin")
    admin.post("/abrechnung/erstellen", data=MAERZ)
    con = db(app)
    aid = con.execute("SELECT id FROM abrechnungen").fetchone()[0]
    admin.post(f"/abrechnung/{aid}/stornieren")
    r = admin.post(f"/abrechnung/{aid}/stornieren", follow_redirects=True)
    assert r.status_code == 200 and "Abrechnung RKA-2026-001 ist schon storniert." in r.get_data(as_text=True)
    assert con.execute("SELECT COUNT(*) FROM protokoll WHERE aktion = 'Abrechnung storniert'").fetchone()[0] == 1


# ---------------------------------------------------------------- Entwurf ändern oder löschen und zugleich festschreiben
def erika_client(app):
    """Eine zweite, eigene Anmeldung von erika (wie ein zweites Fenster)."""
    c = app.test_client()
    anmelden(c, "erika", "eigenes-pw-123")
    return c


def bremse(monkeypatch, modul, name, sekunden=0.5):
    """Macht eine Funktion langsam – so liegt die zweite Anfrage sicher zwischen Prüfen und Speichern der ersten."""
    echt = getattr(modul, name)

    def langsam(*args, **kwargs):
        time.sleep(sekunden)
        return echt(*args, **kwargs)
    monkeypatch.setattr(modul, name, langsam)


def spaeter(auftrag, sekunden=0.15):
    def laufen():
        time.sleep(sekunden)
        return auftrag()
    return laufen


def nach_dem_festschreiben_geaendert(con, objekt: str) -> bool:
    aktionen = [z[0] for z in con.execute("SELECT aktion FROM protokoll WHERE objekt = ? ORDER BY id", (objekt,))]
    fest = max((i for i, a in enumerate(aktionen) if a.endswith("festgeschrieben")), default=None)
    return fest is not None and any(a.endswith(("geändert", "gelöscht")) for a in aktionen[fest + 1:])


def test_reise_aendern_und_festschreiben_gleichzeitig(app, monkeypatch):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    zweites_fenster = erika_client(app)
    reise(erika, ziel="Hamburg")
    con = db(app)
    rid = con.execute("SELECT id FROM reisen").fetchone()[0]
    bremse(monkeypatch, rk.views, "_formular_daten")
    geaendert = {"beginn_datum": "2026-03-10", "beginn_zeit": "07:00", "ende_datum": "2026-03-10", "ende_zeit": "08:00",
                 "ziel": "Bremen", "land": "Deutschland", "anlass": "geändert", "km": "0"}
    ergebnisse = gleichzeitig(lambda: erika.post(f"/reise/{rid}", data=geaendert),
                              spaeter(lambda: zweites_fenster.post(f"/reise/{rid}/festschreiben")))
    assert all(getattr(r, "status_code", None) == 302 for r in ergebnisse), ergebnisse
    z = con.execute("SELECT * FROM reisen WHERE id = ?", (rid,)).fetchone()
    assert z["status"] == "festgeschrieben"
    # Das festgehaltene Ergebnis gehört zu genau den Angaben, die in der Reise stehen
    assert json.loads(z["ergebnis_json"])["bis"] == z["ende"]
    assert not nach_dem_festschreiben_geaendert(con, z["nr"])


def test_reise_loeschen_und_festschreiben_gleichzeitig(app, monkeypatch):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    zweites_fenster = erika_client(app)
    reise(erika, ziel="Hamburg")
    con = db(app)
    rid, nr = con.execute("SELECT id, nr FROM reisen").fetchone()
    bremse(monkeypatch, rk.views, "_verlauf")  # nur das Löschen fragt den Verlauf ab
    ergebnisse = gleichzeitig(lambda: erika.post(f"/reise/{rid}/loeschen"),
                              spaeter(lambda: zweites_fenster.post(f"/reise/{rid}/festschreiben")))
    assert all(getattr(r, "status_code", None) in (302, 404) for r in ergebnisse), ergebnisse
    # Entweder gelöscht (dann nie festgeschrieben) oder festgeschrieben (dann noch da) – nie beides
    assert not nach_dem_festschreiben_geaendert(con, nr)
    z = con.execute("SELECT status FROM reisen WHERE id = ?", (rid,)).fetchone()
    assert z is None or z["status"] == "festgeschrieben"


def test_bewirtung_aendern_und_festschreiben_gleichzeitig(app, monkeypatch):
    import rk.bewirtung
    from test_bewirtung import anlegen, beleg
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    zweites_fenster = erika_client(app)
    anlegen(erika)
    con = db(app)
    bid, nr = con.execute("SELECT id, nr FROM bewirtungen").fetchone()
    bremse(monkeypatch, rk.bewirtung, "formular_daten")
    ergebnisse = gleichzeitig(lambda: erika.post(f"/bewirtung/{bid}", data=beleg(lokal="Anderes Lokal")),
                              spaeter(lambda: zweites_fenster.post(f"/bewirtung/{bid}/festschreiben")))
    assert all(getattr(r, "status_code", None) == 302 for r in ergebnisse), ergebnisse
    assert con.execute("SELECT status FROM bewirtungen WHERE id = ?", (bid,)).fetchone()[0] == "festgeschrieben"
    assert not nach_dem_festschreiben_geaendert(con, nr)


def test_keine_anlage_an_festgeschriebenen_beleg(app):
    """Die Aufbereitung eines Fotos dauert. Wird der Beleg währenddessen festgeschrieben, kommt die Anlage nicht dazu."""
    import io

    from PIL import Image

    import rk.bewirtung as bw
    from rk import belegbild
    from test_bewirtung import anlegen
    admin = admin_einrichten(app)
    anlegen(admin)
    con = db(app)
    veraltet = dict(con.execute("SELECT * FROM bewirtungen").fetchone())  # Stand vor dem Festschreiben
    admin.post(f"/bewirtung/{veraltet['id']}/festschreiben")
    puffer = io.BytesIO()
    Image.new("RGB", (400, 300), (250, 250, 250)).save(puffer, format="JPEG")
    with app.app_context():
        with pytest.raises(belegbild.BildFehler):
            bw.anlage_hinzufuegen(veraltet, puffer.getvalue(), "foto.jpg", "rechnung")
    assert con.execute("SELECT COUNT(*) FROM bewirtung_dateien").fetchone()[0] == 0
    ordner = app.config["DATEN"] + "/bewirtungen/"
    import os
    assert not [n for n in os.listdir(ordner) if "_anlage_" in n]
