"""Kurze Erklärungen hinter den Eingabefeldern – das (i), das jede Person im Profil ausschalten kann.

Alle Texte stehen hier an einem Ort, damit sie sich leicht prüfen und anpassen lassen. Im Template:
`{{ tipp("reise.beginn") }}`, bei Texten je Rolle `{{ tipp("reise.fruehstueck", "an") }}` (Arbeitnehmer)
bzw. `"un"` (Unternehmer), Platzhalter wie `{satz}` über `{{ tipp("reise.km", satz="0,30") }}`.
Die Texte werden immer escaped; HTML ist hier nicht möglich.
"""

TEXTE: dict[str, str | dict[str, str]] = {
    # ------------------------------------------------------------ Reise erfassen
    "reise.reisender": "Für wen du die Reise erfasst. Mitarbeiter bekommen die Pauschalen steuerfrei erstattet, bei Unternehmern "
                       "sind sie Betriebsausgaben. Danach richten sich Mahlzeiten, Übernachtung und Konten.",
    "reise.beginn": "Wann du Wohnung oder Büro verlassen hast – nicht der erste Termin. Davon hängt ab, ob es mehr als "
                    "8 Stunden werden.",
    "reise.ende": "Wann du wieder zu Hause oder im Büro warst. Kommst du genau um Mitternacht zurück, trag 00:00 am Folgetag "
                  "ein; PauschPilot fragt dann nach (Grenzfall).",
    "reise.ohne_uebernachtung": "Nur ankreuzen, wenn die Reise über Mitternacht ging und du nirgends übernachtet hast, z. B. "
                                "Rückfahrt nach Mitternacht oder Nachtfahrt. Bei zwei Kalendertagen werden die Stunden "
                                "zusammengezählt.",
    "reise.ziel": "Ort, an dem du beruflich zu tun hattest, z. B. „Hamburg“. Steht auf dem Beleg für das Finanzamt.",
    "reise.land": "Land des Reiseziels, „Deutschland“ für das Inland. Zu bekannten Orten im Ausland stellt PauschPilot "
                  "das Land selbst ein oder fragt nach. Manche Großstädte haben eigene Sätze. Fehlt ein Land, gilt der "
                  "Satz für Luxemburg. Länder, für die das BMF den Satz eines anderen Landes vorgibt, z. B. Grenada, "
                  "stehen mit in der Liste.",
    "reise.anlass": "Warum du unterwegs warst, z. B. „Kundentermin“ oder „Messe“. Pflichtangabe für das Finanzamt.",
    "reise.kunde": "Freiwillig. Hilft beim Wiederfinden und in der Statistik und steht mit auf der Abrechnung.",
    "reise.fruehstueck_inkl": {
        "an": "Setzt an jedem Morgen nach einer Hotelnacht den Haken bei Frühstück. Läuft das Hotel über die Firma, kürzt "
              "das die Pauschale um 20 % des Satzes für einen vollen Tag.",
        "un": "Setzt an jedem Morgen nach einer Hotelnacht den Haken bei Frühstück. Bei Unternehmern wird nicht gekürzt: "
              "Das Frühstück steht im roten Hinweis für den Steuerberater und wird aus der Hotelrechnung herausgerechnet.",
    },
    "reise.laender_tageweise": "Für Reisen durch mehrere Länder: blendet je Tag eine Länderauswahl ein. Es zählt das Land, "
                               "das du vor 24 Uhr zuletzt erreicht hast.",
    "reise.tag_land": "Land dieses Tages: das Land, das du vor 24 Uhr zuletzt erreicht hast. Am Rückreisetag gilt der letzte "
                      "Tätigkeitsort im Ausland.",
    "reise.fruehstueck": {
        "an": "Haken, wenn der Arbeitgeber das Frühstück gestellt oder veranlasst hat, z. B. im Hotel auf Firmenrechnung. "
              "Kürzt die Pauschale um 20 % des Satzes für einen vollen Tag. Hast du selbst etwas dafür bezahlt, trag den "
              "Betrag im Feld darunter ein: Er mindert die Kürzung dieser Mahlzeit.",
        "un": "Haken, wenn das Frühstück in einer Hotelrechnung steckt. Die Pauschale bleibt ungekürzt; der Betrag erscheint "
              "im roten Hinweis für den Steuerberater auf der Abrechnung.",
    },
    "reise.mittag": {
        "an": "Haken, wenn der Arbeitgeber das Mittagessen gestellt oder veranlasst hat. Kürzt um 40 % des Satzes für einen "
              "vollen Tag. Eine Einladung durch einen Kunden zählt nicht. Hast du selbst etwas dafür bezahlt, trag den "
              "Betrag im Feld darunter ein: Er mindert die Kürzung dieser Mahlzeit.",
        "un": "Haken, wenn das Mittagessen in einer Hotelrechnung steckt (z. B. Halbpension). Die Pauschale bleibt ungekürzt; "
              "der Betrag erscheint im roten Hinweis für den Steuerberater.",
    },
    "reise.abend": {
        "an": "Haken, wenn der Arbeitgeber das Abendessen gestellt oder veranlasst hat. Kürzt um 40 % des Satzes für einen "
              "vollen Tag. Eine Einladung durch einen Kunden zählt nicht. Hast du selbst etwas dafür bezahlt, trag den "
              "Betrag im Feld darunter ein: Er mindert die Kürzung dieser Mahlzeit.",
        "un": "Haken, wenn das Abendessen in einer Hotelrechnung steckt (z. B. Halbpension). Die Pauschale bleibt ungekürzt; "
              "der Betrag erscheint im roten Hinweis für den Steuerberater.",
    },
    "reise.nacht": "Übernachtung ohne Hotelrechnung in der Nacht nach diesem Tag. Gibt es nur bei Mitarbeitern; es gilt die "
                   "Pauschale des Landes, in dem übernachtet wurde. Nicht ankreuzen, wenn die Firma die Unterkunft "
                   "bezahlt hat, sie – auch über einen Kunden – kostenlos gestellt wurde oder du im Fahrzeug geschlafen hast.",
    "reise.km": "Gefahrene Kilometer mit deinem privaten Pkw für diese Reise, hin und zurück. Mit Firmenwagen leer lassen. "
                "Satz: {satz} € je Kilometer.",
    "reise.notiz": "Freiwillig. Steht unter der Reise auf der PDF-Abrechnung, z. B. ein Hinweis für die Buchhaltung.",
    "storno.grund": "Kurz, warum die Reise nicht mehr zählt, z. B. „falsches Rückreisedatum“. Der Grund bleibt im Verlauf "
                    "der Reise sichtbar.",

    # ------------------------------------------------------------ Abrechnung
    "abrechnung.reisender": "Für wen du abrechnest. Hinter dem Namen steht, wie viele Reisen auf Freigabe warten oder "
                            "abgerechnet werden können.",
    "abrechnung.monat": "Abgerechnet wird je Person und Monat. Über „Eigenen Zeitraum wählen“ geht auch ein anderer Zeitraum.",
    "abrechnung.von": "Erster Tag des Zeitraums. Eine Reise zählt in dem Zeitraum, in dem sie endet. Der Zeitraum darf nicht "
                      "über zwei Wirtschaftsjahre gehen – sonst lässt sich keine Abrechnung erstellen.",
    "abrechnung.bis": "Letzter Tag des Zeitraums.",
    "abrechnung.ort": "Ort für die Unterschriftszeile, z. B. der Firmensitz. Leer lassen, wenn die Abrechnung ausgedruckt und "
                      "von Hand unterschrieben wird.",
    "abrechnung.datum": "Datum der Unterschrift. Es darf nicht vor dem Ende der letzten Reise liegen.",
    "abrechnung.unterschrift": "Druckt die im Profil hinterlegte Unterschrift der reisenden Person ins PDF. Ohne Haken bleibt "
                               "das Feld zum Unterschreiben von Hand frei.",
    "abrechnung.unterschrift_ag": "Druckt deine eigene Unterschrift als Arbeitgeber ins PDF. Du hinterlegst sie in deinem Profil.",

    # ------------------------------------------------------------ Benutzer
    "benutzer.name": "Vor- und Nachname. Steht als Reisende/r auf der Abrechnung.",
    "benutzer.benutzername": "Damit meldet sich die Person an: klein geschrieben, ohne Leerzeichen, z. B. „erika“. Lässt sich "
                             "später nicht mehr ändern.",
    "benutzer.rolle": "Nutzer: erfasst die eigenen Reisen. Assistenz: gibt zusätzlich die Reisen anderer Mitarbeiter frei, nie "
                      "die eigenen. Unternehmer: alles, auch Einstellungen, Benutzer und Abrechnung.",
    "benutzer.startpasswort": "Gibst du der Person persönlich. Bei der ersten Anmeldung legt sie ein eigenes fest. „Passwort "
                              "vorschlagen“ erzeugt ein sicheres.",
    "benutzer.startpasswort2": "Zur Kontrolle noch einmal dasselbe Startpasswort.",
    "benutzer.ms_adresse": "Die Anmeldeadresse der Person bei Microsoft (Arbeitskonto eurer Firma), z. B. „erika@firma.de“. "
                          "Nur wer hier eingetragen ist, kommt mit „Mit Microsoft anmelden“ hinein. Leer lassen, wenn "
                          "die Person sich nur mit Passwort anmeldet.",
    "benutzer.ms_nur": "„Nur mit Microsoft“: kein Passwort für PauschPilot, Microsoft übernimmt Passwort und weitere "
                       "Sicherheitsschritte. „Mit Microsoft und Passwort“: beides geht. Für „admin“ bleibt das Passwort "
                       "immer als Notzugang.",
    "benutzer.aktiv": "Ohne Haken kann sich die Person nicht mehr anmelden. Ihre Reisen und Abrechnungen bleiben erhalten.",
    "benutzer.neues_startpasswort": "Nur ausfüllen, wenn die Person ihr Passwort vergessen hat. Sie wird überall abgemeldet und "
                                    "legt bei der nächsten Anmeldung ein eigenes fest.",
    "benutzer.otp_zuruecksetzen": "Nur wenn das Handy weg ist und keine Wiederherstellungscodes mehr da sind. Danach meldet "
                                  "sich die Person wieder nur mit dem Passwort an.",

    # ------------------------------------------------------------ Systemeinstellungen
    "einst.firma": "Name der Firma. Steht auf jeder Abrechnung und ohne Logo auch oben rechts in der Kopfzeile.",
    "einst.strasse": "Anschrift der Firma für den Kopf der Abrechnung.",
    "einst.plz": "Postleitzahl der Firma.",
    "einst.ort": "Ort der Firma. Er wird auch als Ort für die Unterschrift vorgeschlagen.",
    "einst.land": "Leer lassen, wenn die Firma in Deutschland sitzt.",
    "einst.logo_kopf": "Logo oben in der Kopfzeile der App. Nimm eine helle oder weiße Fassung, weil der Hintergrund dunkel ist.",
    "einst.logo_pdf": "Logo oben rechts auf der PDF-Abrechnung. Nimm die normale Fassung für weißes Papier; eine kleine Datei "
                      "hält die PDFs klein. Höchstens 2 MB und 16 Megapixel (z. B. 4.000 × 4.000 Pixel).",
    "einst.farbe_kopf": "Hintergrund der oberen Leiste. Muss dunkel genug für weiße Schrift sein – PauschPilot prüft das beim "
                        "Speichern.",
    "einst.farbe_akzent": "Farbe der Hauptknöpfe und Markierungen. Die Schrift darauf wird automatisch hell oder dunkel.",
    "einst.farbe_zweit": "Für Links, Auswahl und die Überschriften im PDF. Muss auf hellem Grund gut lesbar sein.",
    "einst.abrechnungsart": "Wie Unternehmer ihre eigenen Reisen abrechnen. Einzelunternehmer und Gesellschafter: "
                            "Betriebsausgaben, Mahlzeiten kürzen nicht. Angestellter Geschäftsführer: steuerfreie Erstattung "
                            "durch die GmbH. Im Zweifel den Steuerberater fragen.",
    "einst.skr": "Kontenrahmen deiner Buchhaltung, SKR 03 oder SKR 04 – er steht auf jeder Kontenliste vom Steuerberater. "
                 "„Standardkonten eintragen“ füllt danach die passenden Konten.",
    "einst.konto_vma": "Aufwandskonto für die Verpflegungspauschalen der Unternehmer-Reisen.",
    "einst.konto_fahrt": "Aufwandskonto für die Kilometer mit dem privaten Pkw bei Unternehmer-Reisen.",
    "einst.konto_uebernachtung": "Konto für Übernachtungspauschalen ohne Hotelrechnung. Wird nur beim angestellten "
                                 "Geschäftsführer gebraucht.",
    "einst.gegenkonto": "Woher das Geld kommt – meist die Privateinlage, weil du die Kosten privat getragen hast. Im Zweifel "
                        "trägt es der Steuerberater ein.",
    "einst.an_konto_vma": "Konto für die steuerfreie Erstattung der Verpflegungspauschalen an Mitarbeiter.",
    "einst.an_konto_fahrt": "Konto für die Erstattung der Kilometer an Mitarbeiter.",
    "einst.an_konto_uebernachtung": "Konto für Übernachtungspauschalen ohne Hotelrechnung bei Mitarbeitern.",
    "einst.an_gegenkonto": "Konto, über das die Erstattung bezahlt wird, meist die Bank. Zahlst du mit dem Gehalt aus, nimmt "
                           "der Steuerberater meist ein Verrechnungskonto.",
    "einst.datev_berater": "Beraternummer deines Steuerberaters bei DATEV. Ohne sie lässt sich der Buchungsstapel nicht einlesen.",
    "einst.datev_mandant": "Deine Mandantennummer beim Steuerberater. Ohne sie lässt sich der Buchungsstapel nicht einlesen.",
    "einst.wj_beginn": "Monat, in dem dein Geschäftsjahr beginnt, meist Januar. Eine Abrechnung darf nicht über zwei "
                       "Wirtschaftsjahre gehen. Die Statistik zählt ebenfalls nach diesem Wirtschaftsjahr "
                       "(dort umschaltbar auf das Kalenderjahr).",
    "einst.sachkontenlaenge": "Wie viele Stellen deine Sachkonten haben, meist 4. Muss zur Buchhaltung beim Steuerberater passen.",
    "einst.diktatkuerzel": "Zwei Buchstaben, mit denen DATEV den Buchungsstapel kennzeichnet, z. B. deine Initialen. "
                           "Voreingestellt ist „RK“.",
    "einst.buchung_je": "Eine Buchung je Reise ist am leichtesten nachzuvollziehen. Eine Sammelbuchung je Monat hält die "
                        "Buchhaltung kürzer.",
    "einst.km_satz": "Betrag je gefahrenem Kilometer mit dem privaten Pkw, gesetzlich 0,30 €. Mehr nur eintragen, wenn die "
                     "Gesamtkosten des Autos nachgewiesen sind. Gilt für alle Reisen, die noch nicht festgeschrieben sind.",

    # ------------------------------------------------------------ Profil und Anmeldung
    "profil.name": "Dein Vor- und Nachname. Steht als Reisende/r auf der Abrechnung.",
    "profil.steuersatz": "Dein persönlicher Grenzsteuersatz in Prozent. Nur für die geschätzte Steuerersparnis in der Statistik.",
    "profil.tipps": "Zeigt hinter den Feldern ein (i) mit einer kurzen Erklärung wie dieser. Gilt nur für dich; du kannst es "
                    "hier jederzeit wieder einschalten.",
    "profil.passwort_alt": "Dein jetziges Passwort – beim ersten Mal das Startpasswort.",
    "profil.passwort_neu": "Mindestens 8 Zeichen. Am sichersten ist ein langer Satz, den du dir gut merken kannst.",
    "profil.passwort_neu2": "Zur Kontrolle noch einmal das neue Passwort.",
    "profil.otp_passwort": "Zur Sicherheit noch einmal dein Passwort.",
    "profil.otp_code": "Der sechsstellige Code, den deine Authenticator-App gerade anzeigt, oder einer deiner "
                       "Wiederherstellungscodes.",
    "profil.unterschrift_datei": "Foto oder Scan deiner Unterschrift, am besten dunkler Stift auf weißem Papier. PauschPilot "
                                 "schneidet den Rand ab und macht den Hintergrund durchsichtig.",
    "profil.einverstanden": "Ohne deine Zustimmung wird keine Unterschrift gedruckt. Ziehst du sie zurück, wird die "
                            "Unterschrift gelöscht.",
    "zf.code": "Der sechsstellige Code, den die Authenticator-App nach dem Einscannen anzeigt. Er wechselt alle 30 Sekunden.",
    "zf.passwort": "Zur Sicherheit noch einmal dein Passwort.",
    "anmelden.benutzername": "Deinen Benutzernamen bekommst du von deinem Arbeitgeber. Beim ersten Start heißt das Konto „admin“.",
    "anmelden.passwort": "Beim ersten Mal das Startpasswort, danach dein eigenes. Nach fünf falschen Versuchen ist die "
                         "Anmeldung kurz gesperrt.",
    "anmelden.code": "Der sechsstellige Code aus deiner Authenticator-App oder einer deiner Wiederherstellungscodes.",

    # ------------------------------------------------------------ Bewirtungsbeleg
    "bw.tag": "Der Tag, an dem ihr gegessen habt. Er steht auch auf der Rechnung.",
    "bw.land": "Land, in dem das Lokal liegt. Im Ausland gelten für die Rechnung grundsätzlich dieselben Anforderungen "
               "wie in Deutschland.",
    "bw.lokal": "Name des Restaurants, Cafés oder Hotels – so wie auf der Rechnung. Zusammen mit der Anschrift ist das "
                "der Ort der Bewirtung.",
    "bw.anschrift": "Straße, Postleitzahl und Ort des Lokals, wie auf der Rechnung.",
    "bw.selbst_dabei": "Haken, wenn die bewirtende Person mitgegessen hat. Sie zählt dann bei den Teilnehmern mit.",
    "bw.teilnehmer": "Je Zeile eine Person, zum Beispiel „Erika Mustermann, Muster Messtechnik GmbH“. Alle Gäste mit "
                     "Namen, auch Kolleginnen und Kollegen. Die Firma ist freiwillig.",
    "bw.anlass": "Worum es ging, möglichst konkret: Projekt, Kunde, Thema. „Geschäftsessen“ oder „Kundenpflege“ allein "
                 "reichen dem Finanzamt nicht.",
    "bw.waehrung": "Währung der Rechnung als Kürzel, z. B. EUR, CHF oder USD.",
    "bw.betrag": "Betrag laut Rechnung in deren Währung, ohne Trinkgeld.",
    "bw.trinkgeld": "Trinkgeld, das nicht auf der Rechnung steht. Es gehört zu den Bewirtungskosten, braucht aber einen "
                    "Nachweis.",
    "bw.nachweis": "Womit du das Trinkgeld belegen kannst: auf der Rechnung quittiert, auf dem Kartenbeleg oder per "
                   "Quittung des Empfängers.",
    "bw.betrag_eur": "Nur bei fremder Währung: der Gesamtbetrag in Euro, am besten der Betrag, den die Kreditkarte "
                     "abgebucht hat.",
    "bw.zahlart": "Bei „privat bezahlt“ kann der Unternehmer die Erstattung vermerken, sobald der Beleg freigegeben ist.",
    "bw.rechnung_nr": "Nummer der Rechnung des Lokals. Sie verbindet den Bewirtungsbeleg eindeutig mit der Rechnung.",
    "bw.handschriftlich": "Nur ankreuzen, wenn es keine maschinell erstellte Rechnung gab. Das erkennt das Finanzamt nur in "
                          "Ausnahmefällen im Ausland an, mit Begründung.",
    "bw.begruendung": "Warum es keine maschinell erstellte Rechnung gab, z. B. weil sie im jeweiligen Land nicht "
                      "vorgeschrieben ist.",
    "bw.notiz": "Nur für dich in PauschPilot, erscheint nicht auf dem Beleg.",
    "bw.reise": "Fand die Bewirtung auf einer Dienstreise statt, wähl die Reise. Bei Arbeitnehmern kürzt das Essen dann "
                "die Verpflegungspauschale des Tages; PauschPilot zeigt dir, ob das in der Reise angekreuzt ist.",
    "bw.mahlzeit": "Welche Mahlzeit die Bewirtung war. Frühstück kürzt die Pauschale um 20 %, Mittag- und Abendessen um je "
                   "40 % des vollen Tagessatzes – nur bei Arbeitnehmern, nicht bei Unternehmern.",
    "bw.dateien": "Foto der Rechnung oder eine Rechnung als PDF. PauschPilot erkennt beim Foto die Ränder, zieht den Beleg "
                  "gerade und hängt ihn an das PDF an. Das Original bleibt unverändert gespeichert.",
    "bw.anlage_art": "Was die Datei zeigt: die Rechnung des Lokals oder einen weiteren Nachweis, z. B. den Kartenbeleg mit "
                     "dem Trinkgeld.",
    "bw.farbe": "Schwarzweiß ist auf den meisten Rechnungen am besten lesbar und hält die Datei klein. Farbe lohnt sich, "
                "wenn etwas farbig markiert oder gestempelt ist.",

    # ------------------------------------------------------------ Pauschalen und Sicherung
    "pauschalen.neues_jahr": "Legt die Tabelle für ein neues Jahr als Kopie des angezeigten Jahres an. Einfacher: die "
                             "Import-Datei von pauschpilot.de einlesen – oder PauschPilot aktualisieren, neue Versionen "
                             "bringen das neue Jahr mit.",
    "pauschalen.import_jahr": "Für welches Jahr die Datei gilt. Alle Werte dieses Jahres werden ersetzt – aber nur, wenn "
                              "die ganze Datei in Ordnung ist. Sonst bleibt alles, wie es war.",
    "pauschalen.import_datei": "CSV-Datei mit Semikolon: Land;Ort;24h;An-/Abreisetag;Übernachtung;Hinweis. Die Datei für das "
                               "neue Jahr gibt es auf pauschpilot.de.",
    "pauschalen.land": "Land wie im BMF-Schreiben. So erscheint es in der Länderauswahl der Reisen.",
    "pauschalen.ort": "Nur für Städte mit eigenem Satz, z. B. Mailand. Sonst leer.",
    "pauschalen.voll": "Pauschale für einen vollen Tag mit 24 Stunden Abwesenheit. Davon werden auch die Kürzungen für "
                       "Mahlzeiten berechnet.",
    "pauschalen.teil": "Pauschale für An- und Abreisetag sowie für eintägige Reisen mit mehr als 8 Stunden.",
    "pauschalen.nacht": "Übernachtungspauschale ohne Hotelrechnung, nur für Arbeitnehmer.",
    "pauschalen.hinweis": "Freier Text, der bei Reisen in dieses Land angezeigt wird, z. B. ein Verweis auf ein anderes Land.",
    "pauschalen.loeschen": "Haken setzen und speichern, um die Zeile zu entfernen.",
    "sicherung.datei": "Eine Sicherung, die du hier heruntergeladen hast (ZIP, bis 1 GB). Spiel nur eigene Sicherungen ein, "
                       "nie eine Datei von jemand anderem. Danach sind alle abgemeldet.",
}


def text(schluessel: str, variante: str | None = None, **werte) -> str:
    """Hinweistext zu einem Feld. Bei Texten je Rolle wählt `variante` („an“ oder „un“) die Fassung."""
    eintrag = TEXTE[schluessel]
    if isinstance(eintrag, dict):
        eintrag = eintrag[variante or "an"]
    return eintrag.format(**werte) if werte else eintrag
