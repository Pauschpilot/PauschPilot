"""Berechnung der Verpflegungsmehraufwendungen nach § 9 Abs. 4a EStG.

Alle Geldbeträge werden intern in Cent (int) geführt, damit nicht gerundet
werden muss: die Pauschalen sind volle Euro-Beträge, 20 % bzw. 40 % davon
ergeben immer glatte Cent-Beträge.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

INLAND = "Deutschland"
ERSATZLAND = "Luxemburg"  # BMF: für nicht aufgeführte Länder gilt der Satz für Luxemburg
# BMF-Schreiben zu den Auslandsreisekosten: Länder ohne eigene Zeile, für die ausdrücklich der Satz eines anderen
# Landes gilt (seit Jahren unverändert). Sie stehen mit in der Länderauswahl; eine eigene Tabellenzeile hat Vorrang.
ZUORDNUNG = {
    "Mikronesien": "Philippinen",
    **{land: "Trinidad und Tobago" for land in (
        "Antigua und Barbuda", "Dominica", "Grenada", "Guyana", "St. Kitts und Nevis", "St. Lucia",
        "St. Vincent und die Grenadinen", "Suriname")},
}
UEBRIGEN = "im Übrigen"  # Zeile für den Rest eines Landes, in dem Städte einen eigenen Satz haben
# Länder, die das BMF umbenannt hat (erst der frühere, dann der heutige Name): Jede Gruppe ist dasselbe Land. So
# findet eine Reise nach „Tschechien“ für einen Tag im Jahr 2026 den Satz „Tschechische Republik“ – und umgekehrt.
UMBENANNT = (
    ("Weißrussland", "Belarus"),              # seit 2027
    ("Slowakische Republik", "Slowakei"),     # seit 2027
    ("Tschechische Republik", "Tschechien"),  # seit 2027
)
_NAMEN = {name: gruppe for gruppe in UMBENANNT for name in gruppe}


def namen_des_landes(land: str) -> list[str]:
    """Das Land unter allen Namen, die das BMF dafür verwendet hat – der übergebene Name zuerst."""
    return [land] + [name for name in _NAMEN.get(land, ()) if name != land]


def heutiger_name(land: str) -> str:
    """Name, unter dem das BMF das Land heute führt (für Auswertungen über mehrere Jahre)."""
    return _NAMEN.get(land, (land,))[-1]

ART_TEXT = {
    "eintaegig": "Eintägig",
    "mitternacht": "Über Mitternacht",
    "keine": "Ohne Pauschale",
    "anreise": "Anreisetag",
    "voll": "Voller Tag",
    "abreise": "Abreisetag",
    "teiltag": "Teiltag",
}
ART_KURZ = {
    "eintaegig": "1 Tag",
    "mitternacht": "1 Tag",
    "keine": "–",
    "anreise": "Anreise",
    "voll": "24 Std.",
    "abreise": "Abreise",
    "teiltag": "Teiltag",
}
# „teiltag“: erster bzw. letzter Tag einer Reise über mehr als zwei Kalendertage ohne Übernachtung
EINTAEGIGE_ARTEN = {"eintaegig", "mitternacht", "keine", "teiltag"}

# Grenzfälle, deren steuerliche Behandlung nicht abschließend geklärt ist. PauschPilot rechnet sie nach der
# naheliegenden Auslegung, zeigt beim Speichern ein Hinweisfenster und bittet um Rücksprache.
GRENZFALL_MITTERNACHT = "rueckkehr_mitternacht"
GRENZFALL_OHNE_UEBERNACHTUNG = "mehrtaegig_ohne_uebernachtung"

KUERZUNG_FRUEHSTUECK = Decimal("0.20")
KUERZUNG_MITTAG = Decimal("0.40")
KUERZUNG_ABEND = Decimal("0.40")
KUERZUNG_SATZ = {"f": KUERZUNG_FRUEHSTUECK, "m": KUERZUNG_MITTAG, "a": KUERZUNG_ABEND}
MAHLZEIT_TEXT = {"f": "Frühstück", "m": "Mittagessen", "a": "Abendessen"}
# Zuzahlung zu einer gestellten Mahlzeit (§ 9 Abs. 4a Satz 10 EStG): Was der Arbeitnehmer für die Mahlzeit selbst
# zahlt, mindert die Kürzung genau dieser Mahlzeit, höchstens bis 0 €. In `tage_json` je Tag als Euro-Text unter
# „zf“, „zm“, „za“ (Frühstück, Mittag-, Abendessen).
ZUZAHLUNG_FELD = {"f": "zf", "m": "zm", "a": "za"}
ZUZAHLUNG_HOECHSTENS = 100_000  # 1.000 € in Cent


def cent(euro) -> int:
    """Euro-Betrag (float/str/Decimal) in Cent umrechnen, kaufmännisch gerundet."""
    return int((Decimal(str(euro)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass
class Satz:
    voll: int  # 24 Stunden, Cent
    teil: int  # An-/Abreisetag bzw. mehr als 8 Stunden, Cent
    nacht: int  # Übernachtungspauschale, Cent
    land: str  # tatsächlich verwendeter Schlüssel
    jahr: int  # Jahr der verwendeten Tabelle
    hinweise: list = field(default_factory=list)


class Pauschalen:
    """Nachschlagen der Pauschalen je Jahr und Land."""

    def __init__(self, zeilen):
        # zeilen: Iterable von dicts mit jahr, land, ort, voll, teil, nacht, hinweis
        self.tabelle: dict[int, dict[str, dict]] = {}
        self.teile: dict[str, tuple[str, str]] = {}  # Eintrag → (Land, Ort), aus den Tabellen aller Jahre
        for z in zeilen:
            land, ort = (z["land"] or "").strip(), (z.get("ort") or "").strip()
            schluessel = land_schluessel(land, ort)
            self.tabelle.setdefault(int(z["jahr"]), {})[schluessel] = dict(z)
            self.teile.setdefault(schluessel, (land, ort))
        self.laendernamen = {land for land, _ in self.teile.values()}

    def jahre(self):
        return sorted(self.tabelle)

    def laender(self, jahr: int | None = None, zuordnungen: bool = True):
        """Liste der Länder-Schlüssel (Inland zuerst) für ein Jahr.

        Mit `zuordnungen` kommen die Länder aus `ZUORDNUNG` alphabetisch einsortiert dazu, sofern ihr Zielland im
        Jahr in der Tabelle steht und sie keine eigene Zeile haben."""
        if not self.tabelle:
            return [INLAND]
        if jahr is None or jahr not in self.tabelle:
            jahr = self._naechstes_jahr(jahr or max(self.tabelle))
        zeilen = sorted(
            self.tabelle[jahr].items(),
            key=lambda kv: (kv[0] != INLAND, kv[1].get("sortierung") or 0, kv[0]),
        )
        liste = [k for k, _ in zeilen]
        if zuordnungen:
            vorhanden = set(liste)
            for land, ziel in ZUORDNUNG.items():
                if land in vorhanden or ziel not in vorhanden:
                    continue
                # hinter das letzte Land, das alphabetisch davor liegt (die BMF-Reihenfolge stellt Umlaute teils voran)
                pos = max((i for i, k in enumerate(liste) if k != INLAND and _sortname(k) < _sortname(land)), default=0)
                liste.insert(pos + 1, land)
        return liste

    def auswahl_jahr(self, jahr: int | None = None) -> int | None:
        """Jahr, dessen Tabelle die Länderauswahl für eine Reise liefert, die im Jahr `jahr` beginnt: das Reisejahr
        selbst, wenn seine Tabelle Auslandssätze enthält – sonst das nächstfrühere Jahr mit Auslandssätzen, sonst
        das früheste. Ohne Jahr: das neueste. (Für Jahre vor der ersten BMF-Tabelle gibt es nur die Inlandszeile.)"""
        mit_ausland = sorted(j for j, t in self.tabelle.items() if any(k != INLAND for k in t))
        if not mit_ausland:
            return max(self.tabelle) if self.tabelle else None
        if jahr is None:
            return mit_ausland[-1]
        frueher = [j for j in mit_ausland if j <= jahr]
        return frueher[-1] if frueher else mit_ausland[0]

    def laender_fuer(self, jahr: int | None = None) -> list[str]:
        """Länderauswahl für eine Reise, die im Jahr `jahr` beginnt (siehe `auswahl_jahr`)."""
        return self.laender(self.auswahl_jahr(jahr))

    def land_ort(self, schluessel: str) -> tuple[str, str]:
        """Eintrag → (Land, Ort). Aus den Tabellen, weil ein Land selbst „ – “ enthalten kann (São Tomé – Príncipe)."""
        if schluessel in self.teile:
            return self.teile[schluessel]
        land, trenner, ort = schluessel.rpartition(" – ")
        if trenner and (land in self.laendernamen or land in _NAMEN):
            return land, ort
        return schluessel, ""

    def schluessel_im_jahr(self, jahr: int, schluessel: str) -> str | None:
        """Eintrag der Tabelle `jahr`, der für `schluessel` gilt – auch wenn das BMF das Land in diesem Jahr anders
        nennt (UMBENANNT) oder anders aufteilt: Hat die Stadt dort keine eigene Zeile, gilt „im Übrigen“ bzw. der
        Satz des ganzen Landes; steht der Eintrag für das ganze Land und die Tabelle unterscheidet nach Orten, gilt
        „im Übrigen“. None, wenn das Land in der Tabelle des Jahres fehlt."""
        tabelle = self.tabelle.get(jahr)
        if not tabelle or not isinstance(schluessel, str):
            return None
        if schluessel in tabelle:
            return schluessel
        land, ort = self.land_ort(schluessel)
        namen = namen_des_landes(land)
        for o in dict.fromkeys((ort, UEBRIGEN, "")):
            for name in namen:
                kandidat = land_schluessel(name, o)
                if kandidat in tabelle:
                    return kandidat
        return None

    def _hinweis_anderer_eintrag(self, gewaehlt: str, eintrag: str, jahr: int) -> str | None:
        """Hinweis, wenn für den gewählten Eintrag in der Tabelle `jahr` ein anderer gilt. Nur ein anderer Name
        desselben Landes oder „im Übrigen“ statt des ganzen Landes braucht keinen Hinweis – der Satz ist derselbe."""
        ort_gewaehlt = self.land_ort(gewaehlt)[1]
        land, ort = self.land_ort(eintrag)
        if ort_gewaehlt and ort_gewaehlt != UEBRIGEN and ort != ort_gewaehlt:
            return f"„{gewaehlt}“ hat {jahr} keinen eigenen Satz – es gilt der Satz für „{eintrag}“."
        if not ort_gewaehlt and ort == UEBRIGEN:
            return (f"{jahr} gelten für {land} Sätze je Ort – gerechnet mit „{eintrag}“. Für eine Stadt mit eigenem "
                    "Satz bitte den passenden Eintrag als Land wählen.")
        return None

    def zeile(self, jahr, schluessel):
        return self.tabelle.get(jahr, {}).get(schluessel)

    def _naechstes_jahr(self, jahr: int):
        frueher = [j for j in self.tabelle if j <= jahr]
        if frueher:
            return max(frueher)
        return min(self.tabelle)

    def get(self, jahr: int, schluessel: str) -> Satz:
        hinweise = []
        if not self.tabelle:
            raise ValueError("Es sind keine Pauschalen hinterlegt.")
        tab_jahr = jahr
        gewaehlt = schluessel
        # Eintrag in der Tabelle des Reisejahres – auch unter anderem Namen oder ohne eigene Zeile für die Stadt
        eintrag = self.schluessel_im_jahr(jahr, schluessel)
        zeile = self.tabelle[jahr][eintrag] if eintrag else None
        ziel = ZUORDNUNG.get(schluessel)
        if zeile is None and ziel and not any(schluessel in t for t in self.tabelle.values()):
            # Land ohne eigene Zeile, für das laut BMF der Satz eines anderen Landes gilt
            satz = self.get(jahr, ziel)
            satz.hinweise.insert(0, f"Für „{schluessel}“ gilt laut BMF der Satz für {ziel}.")
            return satz
        if zeile is None:
            # in einem anderen Jahr vorhanden?
            kandidaten = [j for j in self.tabelle if self.schluessel_im_jahr(j, schluessel)]
            if kandidaten:
                frueher = [j for j in kandidaten if j <= jahr]
                tab_jahr = max(frueher) if frueher else min(kandidaten)
                eintrag = self.schluessel_im_jahr(tab_jahr, schluessel)
                zeile = self.tabelle[tab_jahr][eintrag]
                if jahr not in self.tabelle:
                    # Ganze Tabelle des Jahres fehlt – Hinweis auch fürs Inland, damit niemand den Jahreswechsel verpasst
                    hinweise.append(
                        f"Für {jahr} ist noch keine Pauschalentabelle angelegt – Werte aus {tab_jahr} verwendet. "
                        f"Bitte unter „Pauschalen“ die Tabelle {jahr} importieren oder anlegen."
                    )
                else:
                    hinweise.append(
                        f"Für {jahr} sind noch keine Pauschalen für „{schluessel}“ hinterlegt – "
                        f"Werte aus {tab_jahr} verwendet. Bitte unter „Pauschalen“ prüfen."
                    )
            else:
                tab_jahr = self._naechstes_jahr(jahr)
                zeile = self.tabelle[tab_jahr].get(ERSATZLAND)
                if zeile is None:
                    raise ValueError(f"Keine Pauschale für „{schluessel}“ gefunden.")
                hinweise.append(
                    f"„{schluessel}“ steht nicht in der Tabelle – nach BMF gilt dann der Satz für Luxemburg."
                )
                eintrag = gewaehlt = ERSATZLAND
        if eintrag != gewaehlt:
            anders = self._hinweis_anderer_eintrag(gewaehlt, eintrag, tab_jahr)
            if anders:
                hinweise.append(anders)
        return Satz(
            voll=cent(zeile["voll"]),
            teil=cent(zeile["teil"]),
            nacht=cent(zeile["nacht"] or 0),
            land=eintrag,
            jahr=tab_jahr,
            hinweise=hinweise,
        )


def _sortname(name: str) -> str:
    """Vergleichswert für die alphabetische Einordnung (Umlaute wie Grundbuchstaben)."""
    return (name.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss"))


def land_schluessel(land: str, ort: str = "") -> str:
    land = (land or "").strip()
    ort = (ort or "").strip()
    return f"{land} – {ort}" if ort else land


def _letzter_sonntag(jahr: int, monat: int) -> date:
    d = date(jahr, monat, 31)  # März und Oktober haben 31 Tage
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _als_utc(x: datetime) -> datetime:
    """Ortszeit in Deutschland → UTC, ohne Zeitzonen-Paket (Sommerzeit nach der EU-Regel seit 1996: vom letzten
    Sonntag im März 2 Uhr bis zum letzten Sonntag im Oktober 3 Uhr). In der doppelten Stunde im Oktober gilt die
    erste (Sommerzeit); die Stunde 2 bis 3 Uhr im März gibt es nicht und zählt wie 3 Uhr."""
    so_beginn = datetime.combine(_letzter_sonntag(x.year, 3), time(2))
    so_ende = datetime.combine(_letzter_sonntag(x.year, 10), time(3))
    if so_beginn <= x < so_beginn + timedelta(hours=1):
        x = so_beginn + timedelta(hours=1)
    return x - timedelta(hours=2 if so_beginn <= x < so_ende else 1)


def echte_sekunden(von: datetime, bis: datetime) -> int:
    """Wirklich vergangene Zeit zwischen zwei Uhrzeiten – an den Tagen der Zeitumstellung eine Stunde mehr oder
    weniger als auf der Uhr."""
    return int((_als_utc(bis) - _als_utc(von)).total_seconds())


def stunden_am_tag(beginn: datetime, ende: datetime, tag: date) -> float:
    t0 = datetime.combine(tag, time.min)
    t1 = t0 + timedelta(days=1)
    a, b = max(beginn, t0), min(ende, t1)
    return max(0, echte_sekunden(a, b)) / 3600 if b > a else 0.0


def ganzer_tag(beginn: datetime, ende: datetime, tag: date) -> bool:
    """Ist die Person den ganzen Kalendertag unterwegs (0 bis 24 Uhr)? An den Tagen der Zeitumstellung hat der
    Tag 23 bzw. 25 Stunden – deshalb nicht über die Stundenzahl prüfen."""
    t0 = datetime.combine(tag, time.min)
    return beginn <= t0 and ende >= t0 + timedelta(days=1)


def zuzahlung_cent(wert) -> int:
    """Zuzahlung als Cent (aus „2,50“, „2.50“ oder einer Zahl); leer oder ungültig = 0. Geprüft wird beim Speichern."""
    if wert is None or isinstance(wert, bool):
        return 0
    text = str(wert).strip().replace("€", "").replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[1-9]\d{0,2}(\.\d{3})+", text):  # „1.000“ = 1000, wie in rk/db.py (zahl)
        text = text.replace(".", "")
    try:
        betrag = Decimal(text) if text else Decimal(0)
    except InvalidOperation:
        return 0
    if not betrag.is_finite() or betrag < 0:
        return 0
    return min(int((betrag * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)), ZUZAHLUNG_HOECHSTENS)


def mahlzeiten_liste(tag: dict) -> list[tuple[str, int]]:
    """Die Mahlzeiten, die die Pauschale dieses Tages kürzen, je mit der Zuzahlung in Cent: die angehakten des Tages
    und die von einem anderen Kalendertag derselben Reise (`weitere_mahlzeiten`, siehe `mahlzeiten_anzahl`)."""
    eigene = tag.get("zuzahlung") or {}
    liste = [(k, int(eigene.get(k, 0))) for k in ("f", "m", "a") if tag.get(k)]
    weitere = tag.get("weitere_zuzahlung") or {}
    for k, n in (tag.get("weitere_mahlzeiten") or {}).items():
        liste += [(k, int(weitere.get(k, 0)))] + [(k, 0)] * (int(n) - 1)
    return liste


def _kuerzung_cent(mahlzeiten: list[tuple[str, int]], voll) -> int:
    """Kürzung für Mahlzeiten (20 % Frühstück, je 40 % Mittag-/Abendessen vom 24-Stunden-Satz `voll` in Cent),
    je Mahlzeit gemindert um ihre Zuzahlung, aber nie unter 0 € (BMF-Schreiben vom 25.11.2020, Rz. 77)."""
    voll = Decimal(voll)
    summe = sum((max(Decimal(0), voll * KUERZUNG_SATZ[k] - zuzahlung) for k, zuzahlung in mahlzeiten), Decimal(0))
    return int(summe.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def kuerzung_wert(tag: dict) -> int:
    """Kürzung dieses Tages in Cent (ohne die Grenze „nicht unter 0 €“ für die Pauschale, siehe `kuerze`)."""
    return _kuerzung_cent(mahlzeiten_liste(tag), tag["voll"])


def mahlzeiten_anzahl(tag: dict) -> dict[str, int]:
    """Angehakte Mahlzeiten eines Tages (f, m, a), mitsamt denen, die von einem anderen Kalendertag derselben Reise
    hierher gehören (`weitere_mahlzeiten`, z. B. das Abendessen vor Mitternacht bei einer Reise ohne Übernachtung)."""
    anzahl = {k: int(bool(tag.get(k))) for k in ("f", "m", "a")}
    for k, n in (tag.get("weitere_mahlzeiten") or {}).items():
        anzahl[k] = anzahl.get(k, 0) + int(n)
    return anzahl


def _mahlzeiten_cent(anzahl: dict[str, int], voll) -> int:
    voll = Decimal(voll)
    k = (voll * KUERZUNG_FRUEHSTUECK * anzahl.get("f", 0) + voll * KUERZUNG_MITTAG * anzahl.get("m", 0)
         + voll * KUERZUNG_ABEND * anzahl.get("a", 0))
    return int(k.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def mahlzeiten_wert(tag: dict) -> int:
    """Wert der angehakten Mahlzeiten in Cent (20 % Frühstück, je 40 % Mittag/Abend vom 24-Std.-Satz),
    einschließlich `weitere_mahlzeiten` (siehe `mahlzeiten_anzahl`)."""
    return _mahlzeiten_cent(mahlzeiten_anzahl(tag), tag["voll"])


def kuerze(tag: dict) -> None:
    """Mahlzeitenkürzung anwenden, nie unter 0 €.

    Bei Unternehmern (`kuerzen` = False) kürzen gestellte Mahlzeiten die Pauschale nicht
    (BMF-Schreiben vom 23.12.2014): Ein Frühstück im Hotelpreis wird dort aus der Hotelrechnung herausgerechnet."""
    brutto = tag["brutto"]
    k = kuerzung_wert(tag) if tag.get("kuerzen", True) else 0
    betrag = max(0, brutto - k)
    tag["kuerzung"] = brutto - betrag
    tag["betrag"] = betrag


def _euro_text(cent_betrag: int) -> str:
    return f"{cent_betrag // 100},{cent_betrag % 100:02d} €"


def _datum_text(tag: date) -> str:
    return f"{tag:%d.%m.}"


def berechne_reise(
    beginn: datetime,
    ende: datetime,
    land: str,
    pauschalen: Pauschalen,
    *,
    ohne_uebernachtung: bool = False,
    fruehstueck_inkl: bool = False,
    tage: dict | None = None,
    laender_tageweise: bool = False,
    km: float = 0,
    km_satz_cent: int = 30,
    naechte_pauschal: int = 0,
    uebernachtung_erlaubt: bool = False,
    mahlzeiten_kuerzen: bool = True,
) -> dict:
    """Berechnet eine einzelne Reise. `tage` enthält Angaben je Kalendertag:
    {"2026-03-02": {"land": "...", "f": true, "m": false, "a": false, "u": true}}

    `u` = Übernachtung ohne Hotelrechnung in der Nacht nach diesem Tag (Pauschale des Landes, in dem
    übernachtet wird – das ist das Land des Tages, maßgeblich ist der Ort vor 24 Uhr).
    `naechte_pauschal` ist die frühere Angabe als reine Anzahl (bis Version 1.8); sie gilt nur, wenn
    noch keine Nacht einzeln angegeben ist, und zählt dann ab der ersten Nacht.
    `mahlzeiten_kuerzen` = False bei Reisen von Unternehmern (Betriebsausgaben): Mahlzeiten kürzen dann nicht.

    Grenzfälle (Rückkehr genau um 0:00 Uhr nach mehreren Tagen, mehr als zwei Kalendertage ohne
    Übernachtung) stehen zusätzlich in `grenzfaelle`, damit das Formular nachfragen kann."""
    tage = tage or {}
    if ende <= beginn:
        raise ValueError("Das Ende der Reise muss nach dem Beginn liegen.")
    dauer_h = echte_sekunden(beginn, ende) / 3600
    # Rückkehr genau um 0:00 Uhr: Am neuen Kalendertag war niemand mehr unterwegs – die Reise endet mit
    # dem Vortag, und der war ein voller Tag (24 Stunden).
    ende_mitternacht = ende.time() == time.min and ende.date() > beginn.date()
    letzter_tag = ende.date() - timedelta(days=1) if ende_mitternacht else ende.date()
    anzahl = (letzter_tag - beginn.date()).days + 1
    daten = [beginn.date() + timedelta(days=i) for i in range(anzahl)]
    stunden_je_tag = [stunden_am_tag(beginn, ende, d) for d in daten]
    ganz_je_tag = [ganzer_tag(beginn, ende, d) for d in daten]
    warnungen: list[str] = []
    grenzfaelle: list[dict] = []

    # Ohne Übernachtung über mehr als zwei Kalendertage (z. B. Nachtfahrt): volle Tage mit 24 Stunden
    # bekommen den vollen Satz, die Tage am Anfang und Ende nur bei mehr als 8 Stunden Abwesenheit
    ohne_ue_mehrtaegig = ohne_uebernachtung and anzahl >= 2 and (anzahl > 2 or any(ganz_je_tag))
    mitternacht = anzahl == 2 and ohne_uebernachtung and not ohne_ue_mehrtaegig
    if anzahl > 62:
        warnungen.append("Die Reise dauert länger als zwei Monate – bitte Daten prüfen.")

    if anzahl == 1:
        arten = ["eintaegig"]
    elif mitternacht:
        arten = ["keine", "keine"]
        arten[0 if stunden_je_tag[0] >= stunden_je_tag[1] else 1] = "mitternacht"
    elif ohne_ue_mehrtaegig:
        arten = ["voll" if ganz else "teiltag" for ganz in ganz_je_tag]
        text = (f"Grenzfall: Reise über {anzahl} Kalendertage ohne Übernachtung. PauschPilot setzt den vollen Satz "
                "nur für Tage mit 24 Stunden Abwesenheit an, die übrigen Tage nur bei mehr als 8 Stunden. "
                "Diese Auslegung ist nicht abschließend geklärt.")
        grenzfaelle.append({"art": GRENZFALL_OHNE_UEBERNACHTUNG, "text": text})
        warnungen.append(text)
    elif ende_mitternacht:
        arten = ["anreise"] + ["voll"] * (anzahl - 1)
        text = (f"Grenzfall: Rückkehr genau um 0:00 Uhr. PauschPilot zählt den {_datum_text(letzter_tag)} als "
                f"vollen Tag (24 Stunden) und den {_datum_text(ende.date())} nicht als weiteren Abreisetag. "
                "Diese Auslegung ist nicht abschließend geklärt.")
        grenzfaelle.append({"art": GRENZFALL_MITTERNACHT, "text": text})
        warnungen.append(text)
    else:
        arten = ["anreise"] + ["voll"] * (anzahl - 2) + ["abreise"]

    ergebnis_tage = []
    for i, d in enumerate(daten):
        angabe = tage.get(d.isoformat(), {}) or {}
        land_tag = (angabe.get("land") if laender_tageweise else None) or land
        satz = pauschalen.get(d.year, land_tag)
        art = arten[i]
        hinweise = list(satz.hinweise)
        if art in ("eintaegig", "mitternacht", "teiltag"):
            # eintägig und über Mitternacht zählt die ganze Reise, beim Teiltag nur dieser Kalendertag
            if (stunden_je_tag[i] if art == "teiltag" else dauer_h) > 8:
                brutto = satz.teil
            else:
                brutto = 0
                hinweise.append("Abwesenheit nicht länger als 8 Stunden – keine Pauschale.")
            if art == "mitternacht":
                hinweise.append(
                    "Reise ohne Übernachtung über Mitternacht: Die Abwesenheit wird zusammengerechnet "
                    "und dem Tag mit der längeren Abwesenheit zugeordnet."
                )
        elif art == "keine":
            brutto = 0
        elif art in ("anreise", "abreise"):
            brutto = satz.teil
        else:
            brutto = satz.voll

        standard_f = fruehstueck_inkl and anzahl > 1 and not ohne_uebernachtung and i > 0
        # Zeitspanne, die diesem Kalendertag zugerechnet wird – für den Vergleich mit anderen Reisen am selben Tag.
        # Eintägig und über Mitternacht: die ganze Reise; der Tag ohne Pauschale einer Reise über Mitternacht: keine.
        if art in ("eintaegig", "mitternacht"):
            spanne = (beginn, ende)
        elif art == "keine":
            spanne = None
        else:
            t0 = datetime.combine(d, time.min)
            spanne = (max(beginn, t0), min(ende, t0 + timedelta(days=1)))
        tag = {
            "datum": d.isoformat(),
            "art": art,
            "stunden": round(stunden_am_tag(beginn, ende, d), 2),
            "von": spanne[0].isoformat(timespec="minutes") if spanne else None,
            "bis": spanne[1].isoformat(timespec="minutes") if spanne else None,
            "land": satz.land,
            "land_gewaehlt": land_tag,
            "voll": satz.voll,
            "teil": satz.teil,
            "brutto": brutto,
            "f": bool(angabe.get("f", standard_f)),
            "m": bool(angabe.get("m", False)),
            "a": bool(angabe.get("a", False)),
            "hinweise": hinweise,
            "zuzahlung": {},
            "nacht_moeglich": anzahl > 1 and not (mitternacht or ohne_ue_mehrtaegig) and i < anzahl - 1,
            "nacht_satz": satz.nacht,
            "u": False,
            "nacht": 0,
            "kuerzen": mahlzeiten_kuerzen,
        }
        ergebnis_tage.append(tag)
        for h in satz.hinweise:
            if h not in warnungen:
                warnungen.append(h)

    # Zuzahlungen der Arbeitnehmer zu angehakten Mahlzeiten (bei Unternehmern kürzt ohnehin nichts)
    if mahlzeiten_kuerzen:
        for t in ergebnis_tage:
            angabe = tage.get(t["datum"], {}) or {}
            for k, feld in ZUZAHLUNG_FELD.items():
                betrag = zuzahlung_cent(angabe.get(feld)) if t[k] else 0
                if betrag:
                    t["zuzahlung"][k] = betrag
                    t["hinweise"].append(
                        f"Zuzahlung zum {MAHLZEIT_TEXT[k]} am {_datum_text(date.fromisoformat(t['datum']))}: "
                        f"{_euro_text(betrag)}. Sie mindert die Kürzung dieser Mahlzeit (§ 9 Abs. 4a Satz 10 EStG).")

    # Über Mitternacht ohne Übernachtung gibt es nur eine Pauschale – Mahlzeiten an beiden Kalendertagen kürzen sie
    if mitternacht and mahlzeiten_kuerzen:
        mit_pauschale = next(t for t in ergebnis_tage if t["art"] == "mitternacht")
        ohne = next(t for t in ergebnis_tage if t is not mit_pauschale)
        weitere = {k: 1 for k in ("f", "m", "a") if ohne[k]}
        if weitere:
            mit_pauschale["weitere_mahlzeiten"] = weitere
            if ohne["zuzahlung"]:
                mit_pauschale["weitere_zuzahlung"] = dict(ohne["zuzahlung"])
            ohne_datum = date.fromisoformat(ohne["datum"])
            mit_datum = date.fromisoformat(mit_pauschale["datum"])
            mit_pauschale["hinweise"].append(
                f"Die Mahlzeit am {_datum_text(ohne_datum)} kürzt die Pauschale dieses Tages mit – "
                "bei einer Reise über Mitternacht gibt es nur eine Pauschale.")
            ohne["hinweise"].append(f"Die Mahlzeit an diesem Tag wird bei der Pauschale am "
                                    f"{_datum_text(mit_datum)} abgezogen.")

    for t in ergebnis_tage:
        kuerze(t)

    # Unternehmer: keine Kürzung, aber ein Hinweis, was aus der Hotelrechnung herauszurechnen ist
    if not mahlzeiten_kuerzen:
        mit_mahlzeit = False
        for t in ergebnis_tage:
            wert = mahlzeiten_wert(t)
            if wert:
                mit_mahlzeit = True
                t["hinweise"].append(
                    f"Keine Kürzung (Unternehmer). Steckt die Mahlzeit in einer Hotelrechnung, rechne dort "
                    f"{_euro_text(wert)} als Verpflegung heraus.")
        if mit_mahlzeit:
            warnungen.append(
                "Bei Unternehmern kürzen gestellte Mahlzeiten die Pauschale nicht – auch keine Einladung durch "
                "Kunden (BMF-Schreiben vom 23.12.2014). Ist eine Mahlzeit in einer Hotelrechnung enthalten, "
                "wird sie dort als Verpflegung herausgerechnet.")

    # Fahrtkosten (eigener Pkw, Kilometersatz)
    km = float(km or 0)
    fahrt = int((Decimal(str(km)) * km_satz_cent).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    # Übernachtungspauschalen je Nacht (nur bei Erstattung an Arbeitnehmer zulässig), jeweils mit dem
    # Pauschbetrag des Landes, in dem übernachtet wird
    einzeln = any("u" in (tage.get(t["datum"]) or {}) for t in ergebnis_tage)
    rest = int(naechte_pauschal or 0)
    for t in ergebnis_tage:
        if not t["nacht_moeglich"]:
            continue
        if einzeln:
            t["u"] = bool((tage.get(t["datum"]) or {}).get("u"))
        elif rest > 0:
            t["u"] = True
            rest -= 1
    gewaehlt = [t for t in ergebnis_tage if t["u"]]
    if gewaehlt and not uebernachtung_erlaubt:
        warnungen.append(
            "Übernachtungspauschalen gibt es nur bei Erstattung an Arbeitnehmer – als Unternehmer "
            "werden Hotelkosten mit Rechnung gebucht. Wurde nicht berücksichtigt."
        )
        for t in gewaehlt:
            t["u"] = False
        gewaehlt = []
    if rest > 0 and not einzeln and uebernachtung_erlaubt:
        warnungen.append("Es sind weniger Übernachtungen möglich als angegeben – Anzahl wurde begrenzt.")
    for t in gewaehlt:
        t["nacht"] = t["nacht_satz"]
    naechte = len(gewaehlt)
    uebernachtung = sum(t["nacht"] for t in gewaehlt)

    # Plausibilität: Hinweise auf typische Eingabefehler – sie rechnen nichts um
    if laender_tageweise and anzahl >= 2:
        letzter, davor = ergebnis_tage[-1], ergebnis_tage[-2]
        if letzter["land_gewaehlt"] == INLAND and davor["land"] != INLAND:
            warnungen.append(
                f"Rückreisetag aus dem Ausland ({_datum_text(date.fromisoformat(letzter['datum']))}): Hier gilt der Satz "
                "des letzten Tätigkeitsorts im Ausland – auch wenn du abends in Deutschland ankommst. Bitte das Land "
                "für diesen Tag prüfen.")
    if anzahl == 2 and not ohne_uebernachtung and dauer_h <= 8:
        stunden_text = f"{dauer_h:.1f}".replace(".", ",")
        warnungen.append(
            f"Reise über Mitternacht mit nur {stunden_text} Std. und Übernachtung: Hast du wirklich auswärts "
            "übernachtet? Wenn nicht, „Ohne Übernachtung“ anhaken – dann werden die Stunden zusammengezählt.")
    if fruehstueck_inkl and gewaehlt:
        warnungen.append(
            "„Frühstück im Hotelpreis enthalten“ und Übernachtungspauschale passen nicht zusammen: Die Pauschale gibt "
            "es nur für Nächte ohne Hotelrechnung. Bitte prüfen, ob es eine Hotelrechnung gibt.")

    ergebnis = {
        "tage": ergebnis_tage,
        "von": beginn.isoformat(timespec="minutes"),
        "bis": ende.isoformat(timespec="minutes"),
        "dauer_h": round(dauer_h, 2),
        "anzahl_tage": anzahl,
        "km": km,
        "km_satz_cent": km_satz_cent,
        "naechte": naechte,
        "summen": {},
        "warnungen": warnungen,
        "grenzfaelle": grenzfaelle,
    }
    summiere(ergebnis, fahrt=fahrt, uebernachtung=uebernachtung)
    return ergebnis


def summiere(ergebnis: dict, *, fahrt: int | None = None, uebernachtung: int | None = None) -> None:
    s = ergebnis.get("summen") or {}
    if fahrt is None:
        fahrt = s.get("fahrt", 0)
    if uebernachtung is None:
        uebernachtung = s.get("uebernachtung", 0)
    brutto = sum(t["brutto"] for t in ergebnis["tage"])
    kuerzung = sum(t["kuerzung"] for t in ergebnis["tage"])
    vma = sum(t["betrag"] for t in ergebnis["tage"])
    ergebnis["summen"] = {
        "brutto": brutto,
        "kuerzung": kuerzung,
        "vma": vma,
        "fahrt": fahrt,
        "uebernachtung": uebernachtung,
        "gesamt": vma + fahrt + uebernachtung,
        "tage_teil": sum(1 for t in ergebnis["tage"]
                         if t["art"] in ("anreise", "abreise", "eintaegig", "mitternacht", "teiltag") and t["brutto"]),
        "tage_voll": sum(1 for t in ergebnis["tage"] if t["art"] == "voll"),
    }


def verrechne_ueberschneidungen(reisen: list[dict]) -> None:
    """Regeln über mehrere Reisen derselben Person hinweg (an Ort und Stelle angepasst), je Kalendertag:

    * Je Kalendertag gibt es nur eine Pauschale.
    * Mehrere eintägige Reisen am selben Tag: Die Abwesenheiten werden zusammengerechnet – als Zeitspannen,
      Überschneidungen zählen nur einmal, gemessen in echter Zeit. Mehr als 8 Stunden ergeben die Pauschale.
    * Endet eine Reise an dem Tag, an dem die nächste beginnt, wird nur der höhere Pauschbetrag angesetzt.
    * Die Mahlzeiten aller Reisen des Tages kürzen diese eine Pauschale, und zwar vom 24-Stunden-Satz des Landes,
      das für den Tag maßgebend ist – egal, bei welcher Reise die Mahlzeit angehakt ist (§ 9 Abs. 4a Satz 8 EStG,
      BMF-Schreiben vom 05.12.2025).
    * Reisen, die sich zeitlich überschneiden, bekommen eine Warnung.

    `reisen`: Liste von dicts mit `id`, `nr`, `fest` (bool) und `ergebnis`, wahlweise `daten` (mit `beginn`/`ende`).
    Festgeschriebene Reisen behalten ihre Beträge. Ist dort für einen Tag zu viel angesetzt, bekommen alle Reisen
    dieses Tages eine Warnung – auch wenn alle schon festgeschrieben sind (etwa aus einer älteren Version). Eine
    gespeicherte Warnung dieser Art wird dabei jedes Mal neu bestimmt.

    Jeder angepasste Tag bekommt zusätzlich `verrechnet` = {"art", "mit": [{"id", "nr"}], "stunden"},
    damit das Formular den Grund auch neben dem Ergebnis anzeigen und auf die andere Reise verlinken kann.
    """
    reihenfolge = sorted(reisen, key=lambda r: (not r["fest"], r["beginn"], r["id"]))
    je_tag: dict[str, list[tuple[dict, dict]]] = {}
    for r in reihenfolge:
        if r["ergebnis"] is None:
            continue
        if r["fest"]:
            _zu_viel_warnungen_entfernen(r["ergebnis"])
        for tag in r["ergebnis"]["tage"]:
            je_tag.setdefault(tag["datum"], []).append((r, tag))
    geaendert: dict[int, dict] = {}
    for datum in sorted(je_tag):
        eintraege = je_tag[datum]
        if len(eintraege) > 1:
            for r in _tag_verrechnen(datum, eintraege):
                geaendert[id(r)] = r
    for r in geaendert.values():
        summiere(r["ergebnis"])
    _ueberschneidungen_melden(reihenfolge)


def _zeitpunkt(text) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _vereinigte_sekunden(eintraege: list[tuple[dict, dict]]) -> int:
    """Abwesenheit an einem Kalendertag über mehrere Reisen: Zeitspannen vereinigt, in echter Zeit.
    Der Tag ohne Pauschale einer Reise über Mitternacht zählt nicht – seine Zeit gehört zum anderen Tag."""
    spannen, ohne_spanne = [], 0
    for _, t in eintraege:
        if t["art"] == "keine":
            continue
        von, bis = _zeitpunkt(t.get("von")), _zeitpunkt(t.get("bis"))
        if von and bis:
            spannen.append((von, bis))
        else:  # ältere, festgeschriebene Ergebnisse kennen nur die Stunden des Tages
            ohne_spanne += round(t["stunden"] * 3600)
    gesamt, start, ende = 0, None, None
    for von, bis in sorted(spannen):
        if ende is None or von > ende:
            if ende is not None:
                gesamt += echte_sekunden(start, ende)
            start, ende = von, bis
        else:
            ende = max(ende, bis)
    if ende is not None:
        gesamt += echte_sekunden(start, ende)
    return gesamt + ohne_spanne


def _andere(eintraege: list[tuple[dict, dict]], ohne: dict, nur=None) -> list[dict]:
    """Die anderen Reisen des Tages als [{"id", "nr"}], nach Nummer sortiert."""
    mit = {}
    for r, t in eintraege:
        if r is not ohne and (nur is None or nur(t)):
            mit.setdefault(r["nr"], r["id"])
    return [{"id": i, "nr": n} for n, i in sorted(mit.items())]


def _nummern(liste: list[dict]) -> str:
    return ", ".join(m["nr"] for m in liste)


# So verrechnet, dass der festgeschriebene Tag weniger als seinen eigenen Satz trägt (siehe `_tag_verrechnen`)
_VERRECHNET_GEKUERZT = ("gleicher_tag", "wechsel", "differenz")


def _eigener_betrag(t: dict) -> int:
    """Pauschbetrag vor der Mahlzeitenkürzung, den dieser Kalendertag ohne die anderen Reisen des Tages hätte.

    Bei offenen Reisen ist das `brutto`. Festgeschriebene Tage tragen schon das verrechnete Ergebnis, etwa nur die
    Differenz zum Satz der anderen Reise. Für den maßgebenden Satz des Tages zählt der eigene Satz – sonst würde ein
    schon verrechneter Betrag noch einmal verrechnet."""
    art = (t.get("verrechnet") or {}).get("art")
    if art in _VERRECHNET_GEKUERZT:
        return t["voll"] if t["art"] == "voll" else t["teil"]
    if art == "zusammen":
        return 0  # allein nicht länger als 8 Stunden – die Pauschale kam erst durch die anderen Reisen
    return t["brutto"]


def _ist_zu_viel_warnung(text: str) -> bool:
    return " zu viel angesetzt: " in text and "(festgeschrieben)" in text


def _zu_viel_warnungen_entfernen(ergebnis: dict) -> None:
    """Gespeicherte Warnungen „… zu viel angesetzt“ einer festgeschriebenen Reise galten für den Stand beim
    Speichern. Sie werden mit den heutigen Reisen des Tages neu bestimmt (die Beträge bleiben, wie sie sind)."""
    ergebnis["warnungen"] = [w for w in ergebnis.get("warnungen", []) if not _ist_zu_viel_warnung(w)]
    for t in ergebnis["tage"]:
        t["hinweise"] = [h for h in t.get("hinweise", []) if not _ist_zu_viel_warnung(h)]


def _zu_viel_warnung(datum: str, fest: list[tuple[dict, dict]], zu_viel: int, ziel_brutto: int,
                     f_brutto: int) -> str | None:
    """Warnung, wenn die festgeschriebenen Reisen eines Tages zusammen mehr ansetzen, als dem Tag zusteht."""
    if zu_viel <= 0:
        return None
    namen = _nummern(_andere(fest, None, nur=lambda t: t["betrag"] > 0))
    if not ziel_brutto:
        grund = "Die Reisen des Tages ergeben zusammen nicht mehr als 8 Stunden Abwesenheit."
    elif f_brutto > ziel_brutto:
        grund = "Je Kalendertag gibt es nur eine Pauschale."
    else:
        grund = "Die Mahlzeiten aller Reisen des Tages kürzen die eine Pauschale."
    return (f"Am {_datum_text(date.fromisoformat(datum))} ist bei {namen} (festgeschrieben) {_euro_text(zu_viel)} "
            f"zu viel angesetzt: {grund} Bitte {namen} stornieren und als Kopie neu erfassen.")


def _warnung_anhaengen(r: dict, t: dict, text: str) -> None:
    if text not in r["ergebnis"]["warnungen"]:
        r["ergebnis"]["warnungen"].append(text)
    if text not in t["hinweise"]:
        t["hinweise"].append(text)


def _tag_verrechnen(datum: str, eintraege: list[tuple[dict, dict]]) -> list[dict]:
    """Ein Kalendertag mit mehreren Reisen. Gibt die offenen Reisen zurück, deren Ergebnis sich geändert hat.
    Festgeschriebene Reisen behalten ihren Stand; ist dort zu viel angesetzt, warnen alle Reisen des Tages."""
    fest = [(r, t) for r, t in eintraege if r["fest"]]
    offen = [(r, t) for r, t in eintraege if not r["fest"]]
    eintaegig = all(t["art"] in EINTAEGIGE_ARTEN for _, t in eintraege)
    eigen = {id(t): _eigener_betrag(t) for _, t in eintraege}
    nach_beginn = sorted(eintraege, key=lambda e: (e[0]["beginn"], e[0]["id"]))

    # 1. Die eine Pauschale des Tages, aus den eigenen Sätzen der Reisen (bei gleich hohen zählt die frühere Reise)
    sekunden = 0
    if eintaegig:
        kandidaten = [e for e in nach_beginn if e[1]["art"] != "keine"] or nach_beginn
        massgebend = max(kandidaten, key=lambda e: e[1]["teil"])
        sekunden = _vereinigte_sekunden(eintraege)
        ziel_brutto = massgebend[1]["teil"] if sekunden > 8 * 3600 else 0
        ziel_brutto = max([ziel_brutto] + list(eigen.values()))
    else:
        massgebend = max(nach_beginn, key=lambda e: eigen[id(e[1])])
        ziel_brutto = eigen[id(massgebend[1])]
    f_brutto = sum(t["brutto"] for _, t in fest)
    f_betrag = sum(t["betrag"] for _, t in fest)
    if not ziel_brutto and not f_betrag:
        return []  # an diesem Tag gibt es keine Pauschale – alle Beträge sind schon 0

    # 2. Mahlzeiten aller Reisen kürzen die eine Pauschale (vom 24-Stunden-Satz des maßgebenden Landes)
    mahlzeiten: list[tuple[str, int]] = []  # (Art, Zuzahlung) aller Reisen des Tages
    eigene: dict[int, int] = {}
    for r, t in eintraege:
        if t["art"] == "keine":
            continue  # bei einer Reise über Mitternacht zählt die Mahlzeit beim anderen Tag
        liste = mahlzeiten_liste(t)
        eigene[id(t)] = len(liste)
        mahlzeiten += liste
    m = massgebend[1]
    kuerzung = _kuerzung_cent(mahlzeiten, m["voll"]) if ziel_brutto and m.get("kuerzen", True) else 0
    ziel_betrag = max(0, ziel_brutto - kuerzung)
    warnung = _zu_viel_warnung(datum, fest, f_betrag - ziel_betrag, ziel_brutto, f_brutto)
    if warnung:
        for r, t in fest:
            _warnung_anhaengen(r, t, warnung)
    if not offen:
        return []  # alle Reisen des Tages sind festgeschrieben – es ändert sich nichts

    # 3. Verteilen: Festgeschriebene Reisen behalten ihren Stand, eine offene Reise trägt den Rest
    mit_pauschale = [e for e in offen if e[1]["brutto"] > 0]
    traeger = max(mit_pauschale, key=lambda e: e[1]["brutto"]) if mit_pauschale else offen[-1]
    rest_brutto = max(0, ziel_brutto - f_brutto)
    if not eintaegig:  # am Wechseltag trägt eine Reise höchstens ihren eigenen Satz
        rest_brutto = min(rest_brutto, eigen[id(traeger[1])])
    rest_betrag = min(rest_brutto, max(0, ziel_betrag - f_betrag))
    if rest_brutto:
        bei = [{"id": traeger[0]["id"], "nr": traeger[0]["nr"]}]
    else:
        bei = _andere(fest, None, nur=lambda t: t["brutto"] > 0)

    geaendert = []
    for r, t in offen:
        vorher = (t["brutto"], t["betrag"], len(t["hinweise"]))
        andere = _andere(eintraege, r)
        neu_brutto, neu_betrag = (rest_brutto, rest_betrag) if t is traeger[1] else (0, 0)
        if neu_brutto < t["brutto"]:
            if neu_brutto == 0 and eintaegig:
                t["verrechnet"] = {"art": "gleicher_tag", "mit": andere}
                t["hinweise"].append(f"Für diesen Tag ist die Pauschale schon bei {_nummern(bei)} berücksichtigt "
                                     "(mehrere Reisen am selben Tag).")
            elif neu_brutto == 0:
                t["verrechnet"] = {"art": "wechsel", "mit": andere}
                t["hinweise"].append(f"An diesem Tag endet bzw. beginnt auch {_nummern(andere)}: Es zählt nur der "
                                     "höhere Pauschbetrag, der dort schon angesetzt ist.")
            else:
                t["verrechnet"] = {"art": "differenz", "mit": andere}
                t["hinweise"].append(f"An diesem Tag endet bzw. beginnt auch {_nummern(andere)}: Es zählt nur der "
                                     "höhere Pauschbetrag – hier wird nur die Differenz angesetzt.")
        elif neu_brutto > t["brutto"]:
            stunden_text = f"{sekunden / 3600:.1f}".replace(".", ",")
            t["verrechnet"] = {"art": "zusammen", "mit": andere, "stunden": round(sekunden / 3600, 2)}
            t["hinweise"] = [h for h in t["hinweise"] if "nicht länger als 8" not in h]
            t["hinweise"].append(f"Abwesenheiten mit {_nummern(andere)} am selben Tag zusammengerechnet "
                                 f"({stunden_text} Std.) – Pauschale wird hier angesetzt.")
        if kuerzung and neu_brutto:  # trägt die Pauschale: Mahlzeiten der anderen Reisen kürzen hier mit
            fremde = _andere(eintraege, r, nur=lambda x: eigene.get(id(x), 0) > 0)
            if fremde:
                t.setdefault("verrechnet", {"art": "mahlzeiten", "mit": fremde})
                t["hinweise"].append(f"Mahlzeiten aus {_nummern(fremde)} an diesem Tag sind hier mitgekürzt – "
                                     "je Tag gibt es nur eine Pauschale.")
        elif kuerzung and eigene.get(id(t), 0) and bei:  # die eigene Mahlzeit kürzt die Pauschale woanders
            t["kuerzung_bei"] = _nummern(bei)  # für die Spalte „Kürzung“: „bei R-…“ statt „–“
            t["hinweise"].append(f"Die Mahlzeit an diesem Tag kürzt die Pauschale bei {_nummern(bei)} – "
                                 "je Tag gibt es nur eine Pauschale.")
        if warnung:
            _warnung_anhaengen(r, t, warnung)
        t["brutto"], t["betrag"] = neu_brutto, neu_betrag
        t["kuerzung"] = neu_brutto - neu_betrag
        if (t["brutto"], t["betrag"], len(t["hinweise"])) != vorher:
            geaendert.append(r)
    return geaendert


def _spanne_text(von: datetime, bis: datetime) -> str:
    if von.date() == bis.date():
        return f"{von:%d.%m.} {von:%H:%M}–{bis:%H:%M}"
    return f"{von:%d.%m. %H:%M} – {bis:%d.%m. %H:%M}"


def _reise_spanne(r: dict) -> tuple[datetime, datetime] | None:
    erg, daten = r["ergebnis"] or {}, r.get("daten") or {}
    von, bis = _zeitpunkt(erg.get("von") or daten.get("beginn")), _zeitpunkt(erg.get("bis") or daten.get("ende"))
    return (von, bis) if von and bis else None


def _ueberschneidungen_melden(reisen: list[dict]) -> None:
    """Warnung an offenen Reisen, die sich zeitlich mit einer anderen Reise derselben Person überschneiden."""
    spannen = sorted(((s, r) for r in reisen if r["ergebnis"] is not None and (s := _reise_spanne(r))),
                     key=lambda x: x[0])
    for i, ((von1, bis1), r1) in enumerate(spannen):
        for (von2, bis2), r2 in spannen[i + 1:]:
            if von2 >= bis1:
                break
            for r, anderer, von, bis in ((r1, r2, von2, bis2), (r2, r1, von1, bis1)):
                if r["fest"]:
                    continue
                text = (f"Überschneidet sich zeitlich mit {anderer['nr']} ({_spanne_text(von, bis)}). Eine Abwesenheit "
                        "zählt nur einmal – ist eine der Reisen doppelt erfasst?")
                if text not in r["ergebnis"]["warnungen"]:
                    r["ergebnis"]["warnungen"].append(text)
