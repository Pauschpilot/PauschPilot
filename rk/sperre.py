"""Bremse gegen das Durchprobieren von Passwörtern bei der Anmeldung.

Fehlversuche werden im Arbeitsspeicher gezählt, und zwar je Benutzername und Adresse (Rechner) und je
Adresse über alle Benutzernamen. Ab MAX_KONTO bzw. MAX_ADRESSE Fehlversuchen ist die Anmeldung gesperrt,
zuerst eine Minute, danach bei jedem weiteren Fehlversuch doppelt so lange (höchstens eine Stunde).
Während einer Sperre wird das Passwort gar nicht erst geprüft. Nach einem Tag ohne Fehlversuch beginnt die
Zählung neu, ebenso nach einem Neustart – von außen lässt sich kein Neustart auslösen.

Weil nach Benutzername *und* Adresse gezählt wird, kann jemand von außen nicht das Konto einer Person
für alle sperren, die von einem anderen Rechner aus arbeitet.

Bei IPv6 zählt nicht die einzelne Adresse, sondern ihr Netz (die ersten 64 Bit). Ein Anschluss bekommt dort ein
ganzes Netz mit beliebig vielen Adressen – wer für jeden Versuch eine andere nimmt, würde sonst nie gebremst.
"""
import ipaddress
import threading
import time

MAX_KONTO = 5          # Fehlversuche je Benutzername und Adresse bis zur ersten Sperre
MAX_ADRESSE = 20       # Fehlversuche je Adresse, alle Benutzernamen zusammen
SPERRE_START = 60      # Sekunden für die erste Sperre
SPERRE_MAX = 60 * 60   # längste Sperre
VERGESSEN = 24 * 60 * 60
HOECHSTENS = 10_000    # Einträge im Speicher, danach werden alte verworfen


def zaehladresse(adresse: str) -> str:
    """Adresse, unter der Fehlversuche gezählt werden: IPv4 unverändert, IPv6 als Netz („2001:db8:1:2::/64“).
    Eine IPv4-Adresse in IPv6-Schreibweise (::ffff:192.0.2.1) zählt wie die IPv4-Adresse."""
    try:
        ip = ipaddress.ip_address((adresse or "").strip().split("%")[0])
    except ValueError:
        return adresse or ""
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network((int(ip) >> 64 << 64, 64)))


class Bremse:
    def __init__(self, uhr=time.time):
        self._uhr = uhr
        self._sperre = threading.Lock()
        self._eintraege: dict[str, list[float]] = {}  # Schlüssel -> [Fehlversuche, letzter Fehlversuch, gesperrt bis]

    @staticmethod
    def _schluessel(benutzername: str, adresse: str) -> tuple[str, str]:
        name = (benutzername or "").strip().lower()[:64]
        adresse = zaehladresse(adresse)
        return f"konto:{name}|{adresse}", f"adresse:{adresse}"

    def gesperrt_bis(self, benutzername: str, adresse: str) -> float | None:
        """Zeitpunkt (Unix-Zeit), bis zu dem keine Anmeldung angenommen wird – sonst None."""
        jetzt = self._uhr()
        with self._sperre:
            bis = max((self._eintraege[s][2] for s in self._schluessel(benutzername, adresse)
                       if s in self._eintraege), default=0.0)
        return bis if bis > jetzt else None

    def fehlversuch(self, benutzername: str, adresse: str) -> float | None:
        """Zählt einen Fehlversuch. Gibt das Ende der Sperre zurück, wenn jetzt gesperrt wird."""
        jetzt = self._uhr()
        gesperrt = None
        with self._sperre:
            self._aufraeumen(jetzt)
            for schluessel, grenze in zip(self._schluessel(benutzername, adresse), (MAX_KONTO, MAX_ADRESSE)):
                e = self._eintraege.get(schluessel)
                if e is None or jetzt - e[1] > VERGESSEN:
                    e = self._eintraege[schluessel] = [0, jetzt, 0.0]
                e[0] += 1
                e[1] = jetzt
                if e[0] >= grenze:
                    dauer = min(SPERRE_START * 2 ** min(e[0] - grenze, 12), SPERRE_MAX)
                    e[2] = jetzt + dauer
                    gesperrt = max(gesperrt or 0.0, e[2])
        return gesperrt

    def erfolg(self, benutzername: str, adresse: str) -> None:
        """Nach einer erfolgreichen Anmeldung zählt dieser Benutzername von diesem Rechner wieder von vorn."""
        with self._sperre:
            self._eintraege.pop(self._schluessel(benutzername, adresse)[0], None)

    def _aufraeumen(self, jetzt: float) -> None:
        if len(self._eintraege) < HOECHSTENS:
            return
        for s in [s for s, e in self._eintraege.items() if jetzt - e[1] > VERGESSEN and e[2] <= jetzt]:
            del self._eintraege[s]
        if len(self._eintraege) >= HOECHSTENS:
            aelteste = sorted(self._eintraege, key=lambda s: self._eintraege[s][1])[:HOECHSTENS // 2]
            for s in aelteste:
                del self._eintraege[s]
