"""Rückfrage beim Verlassen einer Seite mit ungespeicherten Eingaben (rk/static/app.js)."""
import re
from pathlib import Path

from rk import schutz
from test_app import admin_einrichten, anmelden, reise
from test_bewirtung import anlegen

APP_JS = Path(__file__).resolve().parent.parent / "rk" / "static" / "app.js"


def offen(html: str) -> bool:
    return bool(re.search(r"<body[^>]*\bdata-eingaben-offen", html))


def test_skript_fragt_beim_verlassen():
    js = APP_JS.read_text(encoding="utf-8")
    assert 'addEventListener("beforeunload"' in js and "window.PP.verlassenOk = verlassenOk" in js
    assert f'f.name === "{schutz.FELD}"' in js        # das Prüfzeichen zählt nicht als Eingabe
    assert "data-ohne-warnung" in js and "data-eingaben-offen" in js
    assert "window.PP.verlassenOk(feld.form)" in js    # auch Auswahlfelder, die sofort absenden


def test_seite_nach_fehler_beim_speichern_gilt_als_offen(app):
    admin = admin_einrichten(app)
    assert not offen(admin.get("/reise/neu").get_data(as_text=True))
    r = reise(admin, ziel="")                              # ohne Ziel: Seite kommt mit Fehlermeldung zurück
    assert r.status_code == 200 and offen(r.get_data(as_text=True))
    r = reise(admin)                                       # gespeichert: Weiterleitung, danach nichts offen
    assert r.status_code == 302
    assert not offen(admin.get(r.headers["Location"]).get_data(as_text=True))
    assert not offen(admin.get("/bewirtung/neu").get_data(as_text=True))
    r = anlegen(admin, anlass="")
    assert r.status_code == 200 and offen(r.get_data(as_text=True))


def test_anmeldung_ohne_rueckfrage(app):
    c = app.test_client()
    html = c.get("/anmelden").get_data(as_text=True)
    assert re.search(r'<form method="post"[^>]*data-ohne-warnung', html)
    html = anmelden(c, "admin", "falsch").get_data(as_text=True)
    assert re.search(r'<form method="post"[^>]*data-ohne-warnung', html)


def test_downloads_ohne_rueckfrage():
    """Links, die eine Datei liefern, verlassen die Seite nicht – sie tragen download, sonst fragte app.js unnötig."""
    vorlagen = Path(__file__).resolve().parent.parent / "rk" / "templates"
    for datei, muster in (("abrechnung.html", r"art='(?:csv|zip|storno)'"), ("sicherung.html", r"sicherung_herunterladen"),
                          ("pauschalen.html", r"pauschalen_export")):
        links = re.findall(r"<a [^>]*" + muster + r"[^>]*>", (vorlagen / datei).read_text(encoding="utf-8"))
        assert links and all(re.search(r"\sdownload[\s>]", l) for l in links), (datei, links)
    js = APP_JS.read_text(encoding="utf-8")
    assert 'getAttribute("formtarget")' in js and 'getAttribute("formmethod")' in js  # PDF-Vorschau im neuen Fenster
