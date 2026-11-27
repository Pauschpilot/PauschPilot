"""Grenzfälle der Berechnung und Mahlzeiten bei Unternehmern.

1. Rückkehr genau um 0:00 Uhr       -> der Vortag ist ein voller Tag, kein weiterer Abreisetag (Grenzfall)
2. Mahlzeit vor Mitternacht          -> kürzt bei einer Reise über Mitternacht die eine Pauschale mit
3. Einladung durch Kunden           -> Arbeitnehmer: nicht anhaken (Text); Unternehmer: Mahlzeiten kürzen nie
4. Mehrere Tage ohne Übernachtung    -> nur volle Tage mit 28 €, Rand-Tage nur bei mehr als 8 Stunden (Grenzfall)
5. Flug- und Schiffsreisen           -> Land je Tag von Hand (Hinweis im Formular)
"""
from datetime import datetime

from rk.berechnung import GRENZFALL_MITTERNACHT, GRENZFALL_OHNE_UEBERNACHTUNG, berechne_reise, verrechne_ueberschneidungen
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen
from test_berechnung import P

dt = datetime.fromisoformat


def arten(e):
    return [t["art"] for t in e["tage"]]


# ---------------------------------------------------------------- 1. Rückkehr um 0:00 Uhr

def test_rueckkehr_um_mitternacht_vortag_ist_voller_tag():
    e = berechne_reise(dt("2026-03-02T08:00"), dt("2026-03-04T00:00"), "Deutschland", P)
    assert arten(e) == ["anreise", "voll"]
    assert e["summen"]["vma"] == 1400 + 2800
    assert e["tage"][1]["stunden"] == 24
    assert [g["art"] for g in e["grenzfaelle"]] == [GRENZFALL_MITTERNACHT]
    assert any("Grenzfall: Rückkehr genau um 0:00 Uhr" in w for w in e["warnungen"])
    # Die Nacht zum 04.03. ist keine Übernachtung mehr
    assert [t["nacht_moeglich"] for t in e["tage"]] == [True, False]


def test_tagesreise_bis_mitternacht_ist_eintaegig_ohne_grenzfall():
    e = berechne_reise(dt("2026-03-02T08:00"), dt("2026-03-03T00:00"), "Deutschland", P)
    assert arten(e) == ["eintaegig"]
    assert e["summen"]["vma"] == 1400
    assert e["grenzfaelle"] == []


def test_normale_reise_ohne_grenzfall():
    e = berechne_reise(dt("2026-03-02T08:00"), dt("2026-03-04T18:00"), "Deutschland", P)
    assert e["grenzfaelle"] == []
    assert e["summen"]["vma"] == 5600


# ---------------------------------------------------------------- 2. Mahlzeit vor Mitternacht

def test_mahlzeit_vor_mitternacht_kuerzt_die_pauschale_des_folgetags():
    # 20:00 bis 07:00: 4 Std. am 1. Tag, 7 Std. am 2. Tag -> 14 € am 2. Tag; Abendessen am 1. Tag kürzt mit
    e = berechne_reise(dt("2026-03-02T20:00"), dt("2026-03-03T07:00"), "Deutschland", P,
                       ohne_uebernachtung=True, tage={"2026-03-02": {"a": True}})
    assert arten(e) == ["keine", "mitternacht"]
    assert e["tage"][1]["kuerzung"] == 1120
    assert e["summen"]["vma"] == 280
    assert "Die Mahlzeit am 02.03. kürzt" in " ".join(e["tage"][1]["hinweise"])
    assert "03.03." in " ".join(e["tage"][0]["hinweise"])
    assert e["grenzfaelle"] == []  # eindeutig geregelt, kein Hinweisfenster


def test_mahlzeiten_an_beiden_tagen_nie_unter_null():
    e = berechne_reise(dt("2026-03-02T17:00"), dt("2026-03-03T03:00"), "Deutschland", P,
                       ohne_uebernachtung=True, tage={"2026-03-02": {"a": True}, "2026-03-03": {"f": True}})
    assert e["summen"]["vma"] == 0
    assert e["summen"]["kuerzung"] == 1400


def test_mahlzeit_ueber_mitternacht_bleibt_bei_verrechnung_erhalten():
    """Wird der Tag mit einer anderen Reise verrechnet, darf die zweite Mahlzeit nicht verloren gehen."""
    nacht = berechne_reise(dt("2026-03-02T20:00"), dt("2026-03-03T07:00"), "Deutschland", P,
                           ohne_uebernachtung=True, tage={"2026-03-02": {"a": True}})
    frueh = berechne_reise(dt("2026-03-03T09:00"), dt("2026-03-03T11:00"), "Deutschland", P)
    reisen = [{"id": 1, "nr": "R-1", "fest": False, "beginn": "2026-03-02T20:00", "ergebnis": nacht},
              {"id": 2, "nr": "R-2", "fest": False, "beginn": "2026-03-03T09:00", "ergebnis": frueh}]
    verrechne_ueberschneidungen(reisen)
    assert nacht["summen"]["vma"] == 280


# ---------------------------------------------------------------- 4. Mehrere Tage ohne Übernachtung

def test_drei_tage_ohne_uebernachtung_nur_voller_tag():
    e = berechne_reise(dt("2026-03-01T22:00"), dt("2026-03-03T02:00"), "Deutschland", P, ohne_uebernachtung=True)
    assert arten(e) == ["teiltag", "voll", "teiltag"]
    assert e["summen"]["vma"] == 2800
    assert [g["art"] for g in e["grenzfaelle"]] == [GRENZFALL_OHNE_UEBERNACHTUNG]
    assert not any(t["nacht_moeglich"] for t in e["tage"])
    assert not any("wurde ignoriert" in w for w in e["warnungen"])


def test_drei_tage_ohne_uebernachtung_lange_randtage():
    e = berechne_reise(dt("2026-03-01T06:00"), dt("2026-03-03T20:00"), "Deutschland", P, ohne_uebernachtung=True)
    assert e["summen"]["vma"] == 1400 + 2800 + 1400


def test_ohne_uebernachtung_bei_zwei_tagen_bleibt_mitternachtsregel():
    e = berechne_reise(dt("2026-03-02T17:00"), dt("2026-03-03T03:00"), "Deutschland", P, ohne_uebernachtung=True)
    assert e["grenzfaelle"] == []
    assert e["summen"]["vma"] == 1400


def test_mit_uebernachtung_bleibt_alles_wie_bisher():
    e = berechne_reise(dt("2026-03-01T22:00"), dt("2026-03-03T02:00"), "Deutschland", P)
    assert e["summen"]["vma"] == 1400 + 2800 + 1400
    assert e["grenzfaelle"] == []


# ---------------------------------------------------------------- 3. Unternehmer: Mahlzeiten kürzen nicht

def test_unternehmer_mahlzeiten_kuerzen_nicht_mit_hinweis_zur_hotelrechnung():
    e = berechne_reise(dt("2026-03-02T06:00"), dt("2026-03-04T19:00"), "Deutschland", P,
                       fruehstueck_inkl=True, mahlzeiten_kuerzen=False)
    assert e["summen"]["kuerzung"] == 0
    assert e["summen"]["vma"] == 5600
    assert "rechne dort 5,60 € als Verpflegung heraus" in " ".join(e["tage"][1]["hinweise"])
    assert any("BMF-Schreiben vom 23.12.2014" in w for w in e["warnungen"])


def test_unternehmer_ohne_mahlzeit_ohne_hinweis():
    e = berechne_reise(dt("2026-03-02T06:00"), dt("2026-03-04T19:00"), "Deutschland", P, mahlzeiten_kuerzen=False)
    assert not any("BMF-Schreiben vom 23.12.2014" in w for w in e["warnungen"])


def test_unternehmer_ausland_betrag_vom_landessatz():
    e = berechne_reise(dt("2026-05-04T05:00"), dt("2026-05-05T21:00"), "USA – New York City", P,
                       tage={"2026-05-05": {"f": True}}, mahlzeiten_kuerzen=False)
    assert e["tage"][1]["betrag"] == 4400
    assert "13,20 €" in " ".join(e["tage"][1]["hinweise"])


def _reisedaten(**mehr):
    daten = {"beginn_datum": "2026-03-10", "beginn_zeit": "06:00", "ende_datum": "2026-03-11", "ende_zeit": "20:00",
             "ziel": "Hamburg", "anlass": "Kundentermin", "land": "Deutschland",
             "tage_json": '{"2026-03-11": {"f": true}}'}
    daten.update(mehr)
    return daten


def test_app_kuerzt_nur_bei_arbeitnehmern(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    eid = db(app).execute("SELECT id FROM nutzer WHERE benutzername = 'erika'").fetchone()[0]
    eigene = admin.post("/api/berechnen", data=_reisedaten()).get_json()
    fuer_erika = admin.post("/api/berechnen", data=_reisedaten(nutzer_id=str(eid))).get_json()
    assert eigene["summen"]["vma"] == "28,00 €"       # Unternehmer: keine Kürzung
    assert fuer_erika["summen"]["vma"] == "22,40 €"   # Mitarbeiterin: Frühstück kürzt um 5,60 €


def test_app_angestellter_geschaeftsfuehrer_wird_gekuerzt(app):
    admin = admin_einrichten(app)
    con = db(app)
    con.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES ('abrechnungsart', 'arbeitnehmer')")
    con.commit()
    assert admin.post("/api/berechnen", data=_reisedaten()).get_json()["summen"]["vma"] == "22,40 €"


def test_formular_zeigt_mahlzeiten_text_je_rolle(app):
    admin = admin_einrichten(app)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert 'class="hilfe nur-unternehmer" >' in seite or 'class="hilfe nur-unternehmer">' in seite
    assert "Flug- oder Schiffsreise" in seite and "Österreich" in seite
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    seite = erika.get("/reise/neu").get_data(as_text=True)
    assert "Lädt ein Kunde ein, ohne dass der Arbeitgeber" in seite
    assert 'class="hilfe nur-unternehmer" hidden' in seite


# ---------------------------------------------------------------- Hinweisfenster

def test_api_meldet_grenzfall_mit_rueckfrage_je_rolle(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    daten = _reisedaten(ende_datum="2026-03-12", ende_zeit="00:00", tage_json="{}")
    j = admin.post("/api/berechnen", data=daten).get_json()
    assert j["summen"]["vma"] == "42,00 €"
    assert len(j["grenzfaelle"]) == 1 and "0:00 Uhr" in j["grenzfaelle"][0]
    assert "Steuerberater" in j["rueckfrage"]
    erika = als(app, "erika")
    j = erika.post("/api/berechnen", data=daten).get_json()
    assert "Vorgesetzten" in j["rueckfrage"]
    assert erika.get("/reise/neu").get_data(as_text=True).count('id="grenzfall-fenster"') == 1
    # Ohne Grenzfall bleibt die Liste leer
    assert admin.post("/api/berechnen", data=_reisedaten()).get_json()["grenzfaelle"] == []


def test_grenzfall_steht_bei_der_freigabe(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    erika.post("/reise/neu", data=_reisedaten(ende_datum="2026-03-12", ende_zeit="00:00", tage_json="{}",
                                              festschreiben="1"))
    seite = admin.get("/freigabe").get_data(as_text=True)
    assert "Grenzfall: Rückkehr genau um 0:00 Uhr" in seite


# ---------------------------------------------------------------- Vermerk für den Steuerberater im PDF

def _pdf_text(daten: bytes) -> str:
    import io
    from pypdf import PdfReader
    return " ".join(s.extract_text() for s in PdfReader(io.BytesIO(daten)).pages)


def test_pdf_vermerk_hotelfruehstueck_bei_unternehmern(app):
    from test_app import reise
    admin = admin_einrichten(app)
    reise(admin, tag="2026-03-10", ende_tag="2026-03-12", ziel="Hamburg", fruehstueck_inkl="1")
    text = _pdf_text(admin.get("/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31").data)
    assert "Hinweis für den Steuerberater" in text
    assert "Aus den Hotelrechnungen herauszurechnen: 11,20 €" in text
    assert "Frühstück – 5,60 €" in text


def test_pdf_ohne_mahlzeiten_kein_vermerk(app):
    from test_app import reise
    admin = admin_einrichten(app)
    reise(admin, tag="2026-03-10", ende_tag="2026-03-12", ziel="Hamburg")
    text = _pdf_text(admin.get("/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31").data)
    assert "Hinweis für den Steuerberater" not in text


def test_pdf_mitarbeiter_kein_vermerk(app):
    from test_app import reise
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    erika = als(app, "erika")
    reise(erika, tag="2026-03-10", ende_tag="2026-03-12", ziel="Hamburg", fruehstueck_inkl="1")
    text = _pdf_text(erika.get("/abrechnung/vorschau.pdf?von=2026-03-01&bis=2026-03-31").data)
    assert "Hinweis für den Steuerberater" not in text
    assert "−11,20 €" in text or "-11,20 €" in text
