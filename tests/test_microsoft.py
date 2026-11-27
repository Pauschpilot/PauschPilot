"""Anmeldung mit Microsoft Entra ID: Einrichtung, Ablauf, Prüfung des ID-Tokens, Zuordnung zu PauschPilot-Konten,
„nur Microsoft“ und Notzugang für „admin“. Microsoft selbst wird dabei nachgebildet."""
import base64
import hashlib
import io
import json
import time
import urllib.error
from urllib.parse import parse_qs, urlparse

import pytest

from conftest import START
from rk import create_app, entra
from test_app import admin_einrichten, anmelden, db

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
OID = "99999999-8888-7777-6666-555555555555"
ANDERE_OID = "12121212-3434-5656-7878-909090909090"


@pytest.fixture
def ms_app(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_ENTRA_TENANT", TENANT)
    monkeypatch.setenv("RK_ENTRA_CLIENT_ID", CLIENT)
    monkeypatch.setenv("RK_ENTRA_SECRET", "geheimer-wert")
    monkeypatch.delenv("RK_ADRESSE", raising=False)
    app = create_app(str(tmp_path / "daten"))
    app.config["TESTING"] = True
    return app


def _teil(daten: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(daten).encode()).rstrip(b"=").decode()


def id_token(nonce: str, **aenderung) -> str:
    jetzt = int(time.time())
    inhalt = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": CLIENT, "tid": TENANT,
              "exp": jetzt + 3600, "iat": jetzt, "nonce": nonce, "oid": OID,
              "preferred_username": "erika@muster.de", "name": "Erika Musterfrau"}
    inhalt.update(aenderung)
    return _teil({"alg": "RS256", "typ": "JWT"}) + "." + _teil({k: v for k, v in inhalt.items() if v is not None}) \
        + ".signatur"


def microsoft_anmelden(client, monkeypatch, start="/anmelden/microsoft/start", zurueck=None, **token):
    """Klick auf „Mit Microsoft anmelden“, Anmeldung bei Microsoft, Rückkehr mit Code."""
    r = client.get(start)
    abfrage = parse_qs(urlparse(r.location).query)
    gesendet = {}

    def token_holen(code, verifier):
        gesendet.update(code=code, verifier=verifier)
        werte = {"nonce": abfrage["nonce"][0], **token}
        return {"id_token": id_token(**werte)}

    monkeypatch.setattr(entra, "_token_holen", token_holen)
    antwort = client.get(zurueck or f"/anmelden/microsoft?code=einmal-code&state={abfrage['state'][0]}")
    antwort.gesendet, antwort.abfrage = gesendet, abfrage
    return antwort


def meldung(client, antwort) -> str:
    return client.get(antwort.location).get_data(as_text=True)


def angemeldet(client) -> bool:
    return client.get("/profil").status_code == 200


def nutzer(app, benutzername):
    return db(app).execute("SELECT * FROM nutzer WHERE benutzername = ?", (benutzername,)).fetchone()


def ms_benutzer(admin, benutzername="erika", adresse="Erika@Muster.de", nur=False, passwort="erstes-pw-123"):
    daten = {"benutzername": benutzername, "name": "Erika Musterfrau", "rolle": "nutzer", "ms_adresse": adresse,
             "ms_nur": "1" if nur else "0"}
    if passwort:
        daten.update(passwort=passwort, passwort2=passwort)
    return admin.post("/benutzer", data=daten)


# ---------------------------------------------------------------- Einrichtung
def test_ohne_einrichtung_kein_knopf(app):
    assert app.config["ENTRA"] is None
    c = app.test_client()
    assert "Mit Microsoft anmelden" not in c.get("/anmelden").get_data(as_text=True)
    assert c.get("/anmelden/microsoft/start").status_code == 404
    assert c.get("/anmelden/microsoft?code=x&state=y").status_code == 404


def test_falsche_einrichtung_bleibt_aus(tmp_path, monkeypatch):
    monkeypatch.setenv("RK_PASSWORT", START)
    monkeypatch.setenv("RK_ENTRA_TENANT", "muster.onmicrosoft.com")  # Domain statt Verzeichnis-ID
    monkeypatch.setenv("RK_ENTRA_CLIENT_ID", CLIENT)
    monkeypatch.setenv("RK_ENTRA_SECRET", "x")
    assert create_app(str(tmp_path / "d")).config["ENTRA"] is None


def test_start_leitet_zu_microsoft(ms_app, monkeypatch):
    c = ms_app.test_client()
    seite = c.get("/anmelden?weiter=/abrechnung").get_data(as_text=True)
    assert "Mit Microsoft anmelden" in seite and "/anmelden/microsoft/start?weiter=/abrechnung" in seite
    r = c.get("/anmelden/microsoft/start")
    assert r.location.startswith(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize?")
    q = parse_qs(urlparse(r.location).query)
    assert q["client_id"] == [CLIENT] and q["response_type"] == ["code"] and q["response_mode"] == ["query"]
    assert q["redirect_uri"] == ["https://localhost/anmelden/microsoft"]
    assert q["scope"] == ["openid profile email"] and q["code_challenge_method"] == ["S256"]
    assert len(q["state"][0]) > 30 and len(q["nonce"][0]) > 30
    # Feste Adresse hinter einem Proxy
    monkeypatch.setenv("RK_ADRESSE", "https://pauschpilot.example.com/")
    entra.einrichten(ms_app)
    r = ms_app.test_client().get("/anmelden/microsoft/start")
    assert parse_qs(urlparse(r.location).query)["redirect_uri"] == ["https://pauschpilot.example.com/anmelden/microsoft"]


def test_umleitungs_uri_auf_der_benutzerseite(ms_app):
    admin = admin_einrichten(ms_app)
    seite = admin.get("/benutzer").get_data(as_text=True)
    assert "Anmeldung mit Microsoft" in seite and "<code>https://localhost/anmelden/microsoft</code>" in seite
    assert 'name="ms_adresse"' in seite


# ---------------------------------------------------------------- Anmeldung
def test_anmeldung_verknuepft_das_konto(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    assert nutzer(ms_app, "erika")["ms_adresse"] == "erika@muster.de"
    c = ms_app.test_client()
    r = microsoft_anmelden(c, monkeypatch, start="/anmelden/microsoft/start?weiter=/abrechnung")
    assert r.status_code == 302 and r.location == "/abrechnung"
    assert angemeldet(c)
    # PKCE: der Prüfwert passt zum geheimen Gegenstück, das nur beim Token-Abruf mitgeht
    challenge = base64.urlsafe_b64encode(hashlib.sha256(r.gesendet["verifier"].encode()).digest()).rstrip(b"=")
    assert r.abfrage["code_challenge"] == [challenge.decode()] and r.gesendet["code"] == "einmal-code"
    assert nutzer(ms_app, "erika")["ms_oid"] == OID
    con = db(ms_app)
    assert con.execute("SELECT objekt FROM protokoll WHERE aktion = 'Microsoft-Konto verknüpft'").fetchone()[0] == "erika"
    assert con.execute("SELECT COUNT(*) FROM sitzungen WHERE nutzer_id = ?",
                       (nutzer(ms_app, "erika")["id"],)).fetchone()[0] == 1
    # Später erkennt PauschPilot das Konto an der Objekt-ID, auch mit geänderter Adresse bei Microsoft
    c2 = ms_app.test_client()
    microsoft_anmelden(c2, monkeypatch, preferred_username="erika.neu@muster.de")
    assert angemeldet(c2)


def test_microsoft_ohne_eigenen_code_und_ohne_passwortwechsel(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)  # Startpasswort gesetzt: müsste beim Anmelden mit Passwort geändert werden
    con = db(ms_app)
    con.execute("UPDATE nutzer SET otp_geheimnis = 'JBSWY3DPEHPK3PXP', otp_seit = '2026-11-01T10:00:00' "
                "WHERE benutzername = 'erika'")
    con.commit()
    c = ms_app.test_client()
    microsoft_anmelden(c, monkeypatch)
    assert c.get("/").status_code == 200  # keine Umleitung zum Passwortwechsel oder zur Code-Abfrage


@pytest.mark.parametrize("aenderung", [
    {"iss": "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000000/v2.0"},
    {"aud": "00000000-0000-0000-0000-000000000000"},
    {"tid": "00000000-0000-0000-0000-000000000000"},
    {"exp": int(time.time()) - 3600},
    {"iat": int(time.time()) + 3600},
    {"nonce": "falsch"},
    {"oid": None},
])
def test_falsches_id_token_wird_abgelehnt(ms_app, monkeypatch, aenderung):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    c = ms_app.test_client()
    r = microsoft_anmelden(c, monkeypatch, **aenderung)
    assert r.location == "/anmelden" and "ließ sich nicht bestätigen" in meldung(c, r)
    assert not angemeldet(c) and nutzer(ms_app, "erika")["ms_oid"] is None


def test_rueckkehr_ohne_passenden_vorgang(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    c = ms_app.test_client()
    r = microsoft_anmelden(c, monkeypatch, zurueck="/anmelden/microsoft?code=x&state=fremd")
    assert "abgelaufen oder wurde in einem anderen Fenster" in meldung(c, r) and not angemeldet(c)
    # Ohne vorherigen Start (z. B. untergeschobener Link) geht nichts
    r = ms_app.test_client().get("/anmelden/microsoft?code=x&state=y")
    assert r.location == "/anmelden"
    # Zu lange bei Microsoft
    c = ms_app.test_client()
    r = c.get("/anmelden/microsoft/start")
    with c.session_transaction() as s:
        s["ms_anmeldung"] = dict(s["ms_anmeldung"], zeit=int(time.time()) - 700)
    state = parse_qs(urlparse(r.location).query)["state"][0]
    assert "abgelaufen" in meldung(c, c.get(f"/anmelden/microsoft?code=x&state={state}"))
    # Abbruch bei Microsoft
    c = ms_app.test_client()
    c.get("/anmelden/microsoft/start")
    assert "abgebrochen" in meldung(c, c.get("/anmelden/microsoft?error=access_denied&error_description=x"))
    c.get("/anmelden/microsoft/start")
    text = meldung(c, c.get("/anmelden/microsoft?error=invalid_request&error_description=AADSTS50105"))
    assert "nicht bestätigt (invalid_request)" in text


def test_nicht_freigeschaltet_oder_deaktiviert(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    c = ms_app.test_client()
    r = microsoft_anmelden(c, monkeypatch)
    assert "erika@muster.de ist in PauschPilot nicht freigeschaltet" in meldung(c, r) and not angemeldet(c)
    ms_benutzer(admin)
    uid = nutzer(ms_app, "erika")["id"]
    admin.post(f"/benutzer/{uid}", data={"name": "Erika Musterfrau", "rolle": "nutzer", "ms_feld": "1",
                                         "ms_adresse": "erika@muster.de", "ms_nur": "0"})  # ohne „aktiv“
    c = ms_app.test_client()
    assert "deaktiviert" in meldung(c, microsoft_anmelden(c, monkeypatch)) and not angemeldet(c)


def test_adresse_gehoert_zu_anderem_microsoft_konto(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    microsoft_anmelden(ms_app.test_client(), monkeypatch)  # verknüpft OID
    c = ms_app.test_client()
    r = microsoft_anmelden(c, monkeypatch, oid=ANDERE_OID)  # gleiche Adresse, anderes Konto
    assert "mit einem anderen Microsoft-Konto verknüpft" in meldung(c, r) and not angemeldet(c)
    # Trägt der Unternehmer die Adresse neu ein, wird beim nächsten Anmelden neu verknüpft
    uid = nutzer(ms_app, "erika")["id"]
    admin.post(f"/benutzer/{uid}", data={"name": "Erika Musterfrau", "rolle": "nutzer", "aktiv": "1",
                                         "ms_feld": "1", "ms_adresse": "erika.m@muster.de", "ms_nur": "0"})
    assert nutzer(ms_app, "erika")["ms_oid"] is None
    c = ms_app.test_client()
    microsoft_anmelden(c, monkeypatch, oid=ANDERE_OID, preferred_username="erika.m@muster.de")
    assert angemeldet(c) and nutzer(ms_app, "erika")["ms_oid"] == ANDERE_OID


# ---------------------------------------------------------------- nur Microsoft / Passwort
def test_nur_microsoft(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    r = ms_benutzer(admin, nur=True, passwort="")
    assert "meldet sich mit ihrem Microsoft-Konto erika@muster.de an" in meldung(admin, r)
    n = nutzer(ms_app, "erika")
    assert n["passwort_hash"] is None and n["muss_aendern"] == 0 and n["ms_nur"] == 1
    # Mit Passwort geht es nicht – auch nicht mit dem Startpasswort aus RK_PASSWORT
    c = ms_app.test_client()
    assert "Benutzername oder Passwort stimmt nicht" in anmelden(c, "erika", START).get_data(as_text=True)
    assert not angemeldet(c)
    microsoft_anmelden(c, monkeypatch)
    seite = c.get("/profil").get_data(as_text=True)
    assert "Ein Passwort für PauschPilot gibt es für dein Konto nicht" in seite
    assert 'id="passwort"' not in seite and 'id="zwei-faktor"' not in seite
    assert c.post("/passwort", data={"alt": "x", "neu": "neues-pw-123", "neu2": "neues-pw-123"}).location == "/profil"
    assert c.get("/profil/zwei-faktor").location == "/profil"


def test_umstellen_auf_nur_microsoft_und_zurueck(ms_app, monkeypatch):
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    erika = ms_app.test_client()
    anmelden(erika, "erika", "erstes-pw-123")
    erika.post("/passwort", data={"alt": "erstes-pw-123", "neu": "eigenes-pw-123", "neu2": "eigenes-pw-123"})
    assert angemeldet(erika)
    uid = nutzer(ms_app, "erika")["id"]
    felder = {"name": "Erika Musterfrau", "rolle": "nutzer", "aktiv": "1", "ms_feld": "1", "ms_adresse": "erika@muster.de"}
    admin.post(f"/benutzer/{uid}", data=dict(felder, ms_nur="1"))
    n = nutzer(ms_app, "erika")
    assert n["ms_nur"] == 1 and n["passwort_hash"] is None
    assert not angemeldet(erika)  # überall abgemeldet
    r = anmelden(ms_app.test_client(), "erika", "eigenes-pw-123")
    assert "Benutzername oder Passwort stimmt nicht" in r.get_data(as_text=True)
    # Zurück zu Passwort geht nur mit neuem Startpasswort
    r = admin.post(f"/benutzer/{uid}", data=dict(felder, ms_nur="0"))
    assert "braucht die Person ein Startpasswort" in meldung(admin, r) and nutzer(ms_app, "erika")["ms_nur"] == 1
    admin.post(f"/benutzer/{uid}", data=dict(felder, ms_nur="0", passwort="neues-start-1", passwort2="neues-start-1"))
    n = nutzer(ms_app, "erika")
    assert n["ms_nur"] == 0 and n["muss_aendern"] == 1
    c = ms_app.test_client()
    anmelden(c, "erika", "neues-start-1")
    assert c.get("/").location.startswith("/profil")  # Startpasswort muss geändert werden


def test_altes_passwort_bei_nur_microsoft_gibt_hinweis(ms_app):
    """Hat ein Konto mit „nur Microsoft“ noch ein Passwort (z. B. aus einer älteren Sicherung), führt es nicht hinein."""
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    con = db(ms_app)
    con.execute("UPDATE nutzer SET ms_nur = 1 WHERE benutzername = 'erika'")
    con.commit()
    c = ms_app.test_client()
    assert "Bitte nutze „Mit Microsoft anmelden“" in anmelden(c, "erika", "erstes-pw-123").get_data(as_text=True)
    assert not angemeldet(c)


def test_admin_behaelt_das_passwort(ms_app):
    admin = admin_einrichten(ms_app)
    aid = nutzer(ms_app, "admin")["id"]
    admin.post(f"/benutzer/{aid}", data={"name": "Max Admin", "ms_feld": "1", "ms_adresse": "max@muster.de",
                                         "ms_nur": "1"})
    n = nutzer(ms_app, "admin")
    assert n["ms_adresse"] == "max@muster.de" and n["ms_nur"] == 0 and n["passwort_hash"]
    assert angemeldet(admin)
    c = ms_app.test_client()
    anmelden(c, "admin", "admin-geheim-1")
    assert angemeldet(c)


def test_konten_ohne_passwort_nehmen_kein_startpasswort(ms_app):
    """Das Startpasswort aus RK_PASSWORT gilt nur für „admin“, nie für andere Konten ohne Passwort."""
    admin = admin_einrichten(ms_app)
    ms_benutzer(admin)
    con = db(ms_app)
    con.execute("UPDATE nutzer SET passwort_hash = NULL WHERE benutzername = 'erika'")
    con.commit()
    c = ms_app.test_client()
    anmelden(c, "erika", START)
    assert not angemeldet(c)


def test_benutzer_anlegen_prueft_die_angaben(ms_app):
    admin = admin_einrichten(ms_app)
    r = ms_benutzer(admin, adresse="keine-adresse")
    assert "sieht nicht wie eine E-Mail-Adresse aus" in r.get_data(as_text=True)
    assert nutzer(ms_app, "erika") is None
    r = ms_benutzer(admin, passwort="")  # mit Microsoft und Passwort, aber ohne Startpasswort
    assert "Startpasswort muss mindestens 8 Zeichen" in r.get_data(as_text=True) and nutzer(ms_app, "erika") is None
    ms_benutzer(admin)
    r = ms_benutzer(admin, benutzername="erika2", adresse="ERIKA@muster.de")
    assert "schon bei einem anderen Benutzer eingetragen" in r.get_data(as_text=True)
    assert nutzer(ms_app, "erika2") is None


# ---------------------------------------------------------------- Abruf bei Microsoft
class _Antwort(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_token_abruf(ms_app, monkeypatch):
    gesendet = {}

    def urlopen(anfrage, timeout):
        gesendet.update(url=anfrage.full_url, daten=parse_qs(anfrage.data.decode()), timeout=timeout)
        return _Antwort(json.dumps({"id_token": "a.b.c"}).encode())

    monkeypatch.setattr(entra.urllib.request, "urlopen", urlopen)
    with ms_app.test_request_context(base_url="https://localhost"):
        assert entra._token_holen("code-1", "pruefwert") == {"id_token": "a.b.c"}
    assert gesendet["url"] == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
    d = gesendet["daten"]
    assert d["client_secret"] == ["geheimer-wert"] and d["code_verifier"] == ["pruefwert"] and d["code"] == ["code-1"]
    assert d["grant_type"] == ["authorization_code"]
    assert d["redirect_uri"] == ["https://localhost/anmelden/microsoft"] and gesendet["timeout"] == 15

    def abgelehnt(anfrage, timeout):
        raise urllib.error.HTTPError(anfrage.full_url, 401, "Unauthorized", {},
                                     io.BytesIO(b'{"error": "invalid_client", "error_description": "AADSTS7000222"}'))

    monkeypatch.setattr(entra.urllib.request, "urlopen", abgelehnt)
    with ms_app.test_request_context(), pytest.raises(entra.Fehler, match="RK_ENTRA_SECRET"):
        entra._token_holen("x", "y")

    def offline(anfrage, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(entra.urllib.request, "urlopen", offline)
    with ms_app.test_request_context(), pytest.raises(entra.Fehler, match="nicht erreichbar"):
        entra._token_holen("x", "y")
