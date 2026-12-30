"""Stornieren und Löschen (Review B5 und kleinere Hinweise).

- Wird eine Reise storniert oder gelöscht, mit der eine festgeschriebene Reise verrechnet ist, stimmt deren Ergebnis
  nicht mehr: sofort eine Warnung, und die festgeschriebene Reise zeigt einen Hinweis (bis eine Kopie sie ersetzt).
- Der Storno einer Abrechnung richtet sich nach der Art der Abrechnung, nicht nach der heutigen Rolle.
- Ein als erstattet vermerkter Entwurf ist nicht änderbar oder löschbar; der Abrechnungs-Storno eigener Reisen nimmt
  den Erstattungsvermerk zurück.
- Gelöschte Entwürfe geben ihre Nummer nicht wieder frei.
"""
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen, reise
from test_bewirtung import anlegen


def erika_mit(app, *reisen, festschreiben=True):
    """Mitarbeiterin Erika legt Reisen an (Tag, Ende, Beginnzeit, Endzeit, Zusatz) und schreibt sie fest."""
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    for tag, ende, bz, ez, mehr in reisen:
        reise(erika, tag=tag, ende_tag=ende, beginn_zeit=bz, ende_zeit=ez, **mehr)
    if festschreiben:
        erika.post("/abrechnung/festschreiben", data={"von": "2026-03-01", "bis": "2026-03-31"})
    return admin, erika


def rid(app, nr):
    return db(app).execute("SELECT id FROM reisen WHERE nr = ?", (nr,)).fetchone()[0]


def warnungen_auf_uebersicht(client):
    return client.get("/?jahr=2026").get_data(as_text=True)   # die Reisen dieser Tests liegen in 2026


# ---------------------------------------------------------------- B5: verrechnete Nachbarreisen

def test_wechseltag_storno_warnt_und_markiert_die_nachbarreise(app):
    """Review: A (56 €) und B (14 €, verrechnet mit A) sind festgeschrieben; nach dem Storno von A wären es bei B 28 €."""
    admin, erika = erika_mit(app, ("2026-03-02", "2026-03-04", "07:00", "12:00", {}),
                             ("2026-03-04", "2026-03-05", "15:00", "18:00", {}))
    assert db(app).execute("SELECT COUNT(*) FROM reisen WHERE status = 'festgeschrieben'").fetchone()[0] == 2
    s = erika.post(f"/reise/{rid(app, 'R-2026-001')}/stornieren", data={"grund": "doppelt"},
                   follow_redirects=True).get_data(as_text=True)
    assert "Achtung: R-2026-002 ist am selben Tag mit R-2026-001 verrechnet und schon festgeschrieben" in s
    assert "Am 04.03. mit R-2026-001 (storniert) verrechnet" in warnungen_auf_uebersicht(erika)
    aktion = db(app).execute("SELECT aktion FROM protokoll ORDER BY id DESC").fetchone()[0]
    assert aktion == "Hinweis: verrechnete Reisen nach Storno"


def test_storno_der_reise_mit_der_pauschale_aendert_nichts_an_der_anderen(app):
    admin, erika = erika_mit(app, ("2026-03-02", "2026-03-04", "07:00", "12:00", {}),
                             ("2026-03-04", "2026-03-05", "15:00", "18:00", {}))
    s = erika.post(f"/reise/{rid(app, 'R-2026-002')}/stornieren", data={"grund": "x"},
                   follow_redirects=True).get_data(as_text=True)
    assert "Achtung" not in s
    assert "(storniert) verrechnet" not in warnungen_auf_uebersicht(erika)


def test_zusammengerechnete_stunden_storno(app):
    """Review: X 08–12 und Y 13–18 Uhr, Y hat 14 €. Nach dem Storno von X ergäben 5 Stunden allein 0 €."""
    admin, erika = erika_mit(app, ("2026-03-10", None, "08:00", "12:00", {}),
                             ("2026-03-10", None, "13:00", "18:00", {}))
    erika.post(f"/reise/{rid(app, 'R-2026-001')}/stornieren", data={"grund": "x"})
    assert "Am 10.03. mit R-2026-001 (storniert) verrechnet" in warnungen_auf_uebersicht(erika)


def test_korrigierte_kopie_ersetzt_die_stornierte_reise(app):
    admin, erika = erika_mit(app, ("2026-03-10", None, "08:00", "12:00", {}),
                             ("2026-03-10", None, "13:00", "18:00", {}))
    x = rid(app, "R-2026-001")
    erika.post(f"/reise/{x}/stornieren", data={"grund": "x"})
    reise(erika, tag="2026-03-10", beginn_zeit="08:00", ende_zeit="12:00")
    con = db(app)
    con.execute("UPDATE reisen SET kopie_von = ? WHERE nr = 'R-2026-003'", (x,))
    con.commit()
    assert "(storniert) verrechnet" not in warnungen_auf_uebersicht(erika)


def test_geloeschter_entwurf_warnt_ebenso(app):
    admin, erika = erika_mit(app, ("2026-03-02", "2026-03-04", "07:00", "12:00", {}), festschreiben=False)
    reise(erika, tag="2026-03-04", ende_tag="2026-03-05", beginn_zeit="15:00", ende_zeit="18:00", festschreiben="1")
    b = rid(app, "R-2026-002")
    assert db(app).execute("SELECT status FROM reisen WHERE id = ?", (b,)).fetchone()[0] == "festgeschrieben"
    s = erika.post(f"/reise/{rid(app, 'R-2026-001')}/loeschen", follow_redirects=True).get_data(as_text=True)
    assert "Reise R-2026-001 gelöscht." in s and "Achtung: R-2026-002 ist am selben Tag mit R-2026-001 verrechnet" in s
    assert "Am 04.03. mit R-2026-001 (gelöscht) verrechnet" in warnungen_auf_uebersicht(erika)


# ---------------------------------------------------------------- Abrechnungs-Storno

def test_abrechnungs_storno_nach_art_der_abrechnung(app):
    """Review: Der Storno richtete sich nach der heutigen Rolle. Erika war bei der Abrechnung Mitarbeiterin und ist
    jetzt Unternehmerin – ihre Reisen bleiben trotzdem freigegeben (sie liefen über die Freigabe)."""
    admin, erika = erika_mit(app, ("2026-03-10", None, "06:00", "20:00", {}))
    eid = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    admin.post("/abrechnung/freigeben", data={"fuer": str(eid)})
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31", "fuer": str(eid)})
    aid, art = db(app).execute("SELECT id, art FROM abrechnungen").fetchone()
    assert art == "mitarbeiter"
    con = db(app)
    con.execute("UPDATE nutzer SET rolle = 'unternehmer' WHERE id = ?", (eid,))
    con.commit()
    s = admin.post(f"/abrechnung/{aid}/stornieren", follow_redirects=True).get_data(as_text=True)
    assert "Die Reisen bleiben freigegeben" in s
    assert tuple(db(app).execute("SELECT status, abrechnung_id FROM reisen").fetchone()) == ("freigegeben", None)


def test_abrechnungs_storno_eigener_reisen_nimmt_erstattung_zurueck(app):
    admin = admin_einrichten(app)
    reise(admin)
    admin.post("/abrechnung/erstellen", data={"von": "2026-03-01", "bis": "2026-03-31"})
    aid = db(app).execute("SELECT id FROM abrechnungen").fetchone()[0]
    admin.post(f"/abrechnung/{aid}/erstattet", data={"erstattet": "1"})
    assert db(app).execute("SELECT erstattet_am FROM reisen").fetchone()[0] is not None
    s = admin.post(f"/abrechnung/{aid}/stornieren", follow_redirects=True).get_data(as_text=True)
    assert "Der Erstattungsvermerk bei R-2026-001 wurde zurückgenommen" in s
    assert tuple(db(app).execute("SELECT status, erstattet_am FROM reisen").fetchone()) == ("entwurf", None)


# ---------------------------------------------------------------- Erstattet vermerkter Entwurf

def test_erstatteter_entwurf_ist_nicht_aenderbar_oder_loeschbar(app):
    admin = admin_einrichten(app)
    reise(admin)
    r = rid(app, "R-2026-001")
    admin.post(f"/reise/{r}/erstattet", data={"erstattet": "1"})
    s = admin.post(f"/reise/{r}", data={"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-10",
                                        "ende_zeit": "20:00", "ziel": "Bremen", "land": "Deutschland",
                                        "anlass": "Test", "tage_json": "{}"}, follow_redirects=True).get_data(as_text=True)
    assert "Nimm zuerst den Vermerk zurück, dann kannst du sie ändern." in s
    s = admin.post(f"/reise/{r}/loeschen", follow_redirects=True).get_data(as_text=True)
    assert "Nimm zuerst den Vermerk zurück, dann kannst du sie löschen." in s
    assert db(app).execute("SELECT ziel FROM reisen WHERE id = ?", (r,)).fetchone()[0] == "Hamburg"
    admin.post(f"/reise/{r}/erstattet", data={"erstattet": "0"})
    admin.post(f"/reise/{r}/loeschen")
    assert db(app).execute("SELECT COUNT(*) FROM reisen WHERE id = ?", (r,)).fetchone()[0] == 0


# ---------------------------------------------------------------- Nummern

def test_geloeschte_reisenummer_wird_nicht_wieder_vergeben(app):
    """Review: Nach dem Löschen von R-2026-002 bekam die nächste Reise wieder R-2026-002."""
    admin = admin_einrichten(app)
    reise(admin)
    reise(admin, tag="2026-03-11")
    admin.post(f"/reise/{rid(app, 'R-2026-002')}/loeschen")
    reise(admin, tag="2026-03-12")
    assert [z[0] for z in db(app).execute("SELECT nr FROM reisen ORDER BY id")] == ["R-2026-001", "R-2026-003"]
    reise(admin, tag="2027-01-12")
    assert db(app).execute("SELECT nr FROM reisen ORDER BY id DESC").fetchone()[0] == "R-2027-001"


def test_geloeschte_bewirtungsnummer_wird_nicht_wieder_vergeben(app):
    admin = admin_einrichten(app)
    anlegen(admin)
    admin.post("/bewirtung/1/loeschen", data={})
    anlegen(admin)
    nr = db(app).execute("SELECT nr FROM bewirtungen").fetchone()[0]
    assert nr.endswith("-002")
