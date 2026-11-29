"""Hinweise (i) an den Eingabefeldern: Texte vollständig, Standard an, je Person im Profil abschaltbar."""
import re
from pathlib import Path

from markupsafe import Markup

from rk import tipps
from test_app import admin_einrichten, als, db, mitarbeiter_anlegen

VORLAGEN = Path(__file__).parent.parent / "rk" / "templates"


def anzahl_tipps(seite: str) -> int:
    return seite.count('class="tipp-knopf"')


def test_alle_schluessel_in_den_vorlagen_gibt_es():
    benutzt = set()
    for datei in VORLAGEN.glob("*.html"):
        benutzt |= set(re.findall(r'tipp(?:_rolle)?\("([a-z_]+\.[a-z_0-9]+)"\s*[,)]', datei.read_text(encoding="utf-8")))
    benutzt |= {"einst.logo_kopf", "einst.logo_pdf", "einst.farbe_kopf", "einst.farbe_akzent", "einst.farbe_zweit"}
    assert benutzt - set(tipps.TEXTE) == set()      # kein Feld ohne Text
    assert set(tipps.TEXTE) - benutzt == set()      # kein Text ohne Feld


def test_texte_je_rolle_und_platzhalter():
    assert "kürzt" in tipps.text("reise.fruehstueck", "an").lower()
    assert "roten Hinweis für den Steuerberater" in tipps.text("reise.fruehstueck", "un")
    assert "0,30 €" in tipps.text("reise.km", satz="0,30")
    for eintrag in tipps.TEXTE.values():
        for t in (eintrag.values() if isinstance(eintrag, dict) else [eintrag]):
            assert "<" not in t and len(t) < 330


def test_standard_an_und_im_profil_abschaltbar(app):
    admin = admin_einrichten(app)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert anzahl_tipps(seite) >= 15 and "tipps.js" in seite
    # Ausschalten
    admin.post("/profil", data={"name": "Max Admin", "tipps_feld": "1"})
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert anzahl_tipps(seite) == 0 and "tipps.js" not in seite
    assert db(app).execute("SELECT tipps FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] == 0
    # Wieder einschalten
    admin.post("/profil", data={"name": "Max Admin", "tipps_feld": "1", "tipps": "1"})
    assert anzahl_tipps(admin.get("/reise/neu").get_data(as_text=True)) >= 15


def test_profil_ohne_schalter_aendert_die_einstellung_nicht(app):
    admin = admin_einrichten(app)
    admin.post("/profil", data={"name": "Max Admin", "tipps_feld": "1"})
    admin.post("/profil", data={"name": "Max Admin"})  # z. B. ältere Formulare
    assert db(app).execute("SELECT tipps FROM nutzer WHERE benutzername = 'admin'").fetchone()[0] == 0


def test_jede_person_fuer_sich(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    admin.post("/profil", data={"name": "Max Admin", "tipps_feld": "1"})
    erika = als(app, "erika")
    assert anzahl_tipps(erika.get("/reise/neu").get_data(as_text=True)) >= 15
    assert anzahl_tipps(admin.get("/reise/neu").get_data(as_text=True)) == 0


def test_alle_formulare_haben_hinweise(app):
    admin = admin_einrichten(app)
    for seite in ("/reise/neu", "/abrechnung", "/benutzer", "/einstellungen", "/profil", "/pauschalen", "/sicherung"):
        assert anzahl_tipps(admin.get(seite).get_data(as_text=True)) >= 1, seite
    assert anzahl_tipps(app.test_client().get("/anmelden").get_data(as_text=True)) == 2


def test_hinweis_je_rolle_im_reiseformular(app):
    admin = admin_einrichten(app)
    mitarbeiter_anlegen(admin)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    unternehmer = re.search(r'<span class="nur-unternehmer" >(.*?)</span></span></span>', seite)
    assert unternehmer and "Steuerberater" in unternehmer.group(1)
    seite = als(app, "erika").get("/reise/neu").get_data(as_text=True)
    assert '<span class="nur-unternehmer" hidden>' in seite
    assert "Kürzt die Pauschale um 20 %" in seite


def test_text_wird_escaped(app, monkeypatch):
    monkeypatch.setitem(tipps.TEXTE, "reise.notiz", "<script>x</script>")
    admin = admin_einrichten(app)
    seite = admin.get("/reise/neu").get_data(as_text=True)
    assert "<script>x</script>" not in seite and "&lt;script&gt;x&lt;/script&gt;" in seite
    assert isinstance(Markup("") + "", Markup)


def test_bestehende_konten_haben_hinweise_an(app):
    """Nach dem Update (Spalte neu) sind die Hinweise für alle eingeschaltet."""
    admin_einrichten(app)
    con = db(app)
    assert con.execute("SELECT COUNT(*) FROM nutzer WHERE tipps != 1").fetchone()[0] == 0


def test_hinweis_ueberdeckt_das_feld_nicht():
    """Der Text steht über dem (i), nur ohne Platz oben unter dem Feld – und Klicks gehen durch ihn hindurch.
    (Im Browser geprüft: Reiseformular am PC und Handy, Tagestabelle, (i) am oberen Fensterrand.)"""
    wurzel = Path(__file__).resolve().parents[1] / "rk" / "static"
    js = (wurzel / "tipps.js").read_text(encoding="utf-8")
    css = (wurzel / "style.css").read_text(encoding="utf-8")
    assert "let oben = k.top - hoehe - ABSTAND;" in js and "function feldZu(tipp)" in js
    regel = css[css.index(".tipp-text {"):]
    assert "pointer-events: none;" in regel[:regel.index("}")]
