# PauschPilot – Die clevere Abrechnung von Verpflegungspauschalen

Eine kleine Web-App für deinen eigenen Server – zum Beispiel das NAS im Büro. Rechnest du nur für dich allein ab,
läuft sie auch ohne Server direkt auf einem Windows-PC (siehe Abschnitt 1, „Ohne Server“). Du und deine Mitarbeiter
tragen Geschäftsreisen ein, die App rechnet die
Verpflegungspauschalen nach § 9 Abs. 4a EStG aus und erstellt je Person und Monat:

- eine **PDF-Abrechnung** (Eigenbeleg mit Einzelnachweis je Tag – zum Unterschreiben oder gleich mit Ort, Datum
  und hinterlegter Unterschrift, also ganz ohne Papier) und
- einen **DATEV-Buchungsstapel** (`EXTF_…csv`), den dein Steuerberater direkt einlesen kann.

Beides gibt es auch zusammen als ZIP – zum Hochladen in DATEV Unternehmen online oder per E-Mail an die Kanzlei.

Dazu kommen **Bewirtungsbelege**: Hat eine Restaurantrechnung keinen Vordruck für Bewirtungen – etwa im Ausland –,
fotografierst du sie, trägst Anlass und Teilnehmer ein und bekommst ein PDF mit elektronischer Unterschrift und der
Rechnung als Anlage (siehe Abschnitt 5, „Bewirtungsbelege“).

Am Handy legst du dir PauschPilot wie eine App auf den Startbildschirm (siehe Abschnitt 5, „Am Handy“).

---

## 1. Installation (einmalig, ca. 10 Minuten)

Voraussetzung: ein Rechner, ein NAS oder ein kleiner Linux-Server mit Docker und Docker Compose. Auf den Server
kommt nur die `docker-compose.yml` – das Programm selbst holt sich PauschPilot bei jedem Start von GitHub
(<https://github.com/pauschpilot/PauschPilot>, Zweig `main`). Dort liegt immer die aktuelle, getestete Version.

1. **Ordner anlegen:** Auf dem Server einen Ordner `pauschpilot` anlegen, zum Beispiel dort, wo deine anderen
   Docker-Projekte liegen.
2. **Projekt anlegen:** Die `docker-compose.yml` aus diesem Repo in den Ordner legen und bei `RK_PASSWORT` ein
   eigenes Startpasswort eintragen (mindestens 10 Zeichen). Mit dem Platzhalter `BitteAendern` oder einem zu
   kurzen Passwort lässt PauschPilot niemanden hinein – sonst könnte sich jemand anderes vor dir anmelden.
   - Starten: in der Docker-Oberfläche des Servers ein Compose-Projekt mit diesem Ordner anlegen und starten –
     oder im Ordner `docker compose up -d` ausführen.

   Beim ersten Start lädt der Server das Programm von GitHub und installiert die nötigen Pakete
   (dauert ein bis zwei Minuten, braucht Internet). Danach startet PauschPilot.
   Bei späteren Starts prüft PauschPilot die Pakete nur noch kurz.
3. **Öffnen:** Im Browser die Adresse des Servers mit Port 8091 aufrufen (z. B. `http://192.168.1.20:8091`) und
   mit dem Benutzernamen **`admin`** und dem Startpasswort anmelden. PauschPilot verlangt dann sofort ein eigenes
   Passwort. Über `http://` gehen Passwort und Anmeldung unverschlüsselt durchs Netz – das ist nur im eigenen,
   vertrauenswürdigen Netz in Ordnung. Für alles andere (WLAN mit Gästen, Zugriff von unterwegs) die eigene Adresse
   mit HTTPS unten einrichten.

Optional:
- **Eigene Adresse mit HTTPS (empfohlen):** im Reverse Proxy des Servers eintragen, z. B.
  Quelle `https://pauschpilot.meine-firma.de`, Ziel `http://localhost:8091`. Dann in der `docker-compose.yml`:
  - `RK_PROXY: "1"` aktivieren (Anzahl der Proxys davor). Erst damit erkennt PauschPilot, von welchem Rechner eine
    Anmeldung kommt (die Sperre nach Fehlversuchen trifft nur diesen), und ob sie verschlüsselt ankam.
  - `RK_HTTPS: "ja"` aktivieren. Dann schickt der Browser das Anmelde-Cookie nur noch über HTTPS (Name
    `__Host-pauschpilot`), und PauschPilot bittet Browser, die Adresse ein Jahr lang nur noch über HTTPS aufzurufen
    (HSTS). Ein Aufruf über `http://` funktioniert danach nicht mehr – PauschPilot erklärt das auf der Seite.
  - bei `ports` die Zeile `"127.0.0.1:8091:8000"` statt `"8091:8000"` nehmen. Dann ist PauschPilot nur noch über den
    Proxy erreichbar und nicht zusätzlich unverschlüsselt über Port 8091 von anderen Rechnern. Die Überwachung
    (`/health`) dann über die HTTPS-Adresse laufen lassen.
  - Am Proxy selbst die Weiterleitung von HTTP auf HTTPS einschalten. Ohne Proxy alle drei Zeilen lassen, wie sie sind.
  - Ist PauschPilot aus dem Internet erreichbar, am Proxy zusätzlich die Größe von Anfragen begrenzen (bei nginx
    `client_max_body_size`): 50 MB reichen für alles außer dem Einspielen einer größeren Sicherung – dafür die Grenze
    vorübergehend anheben. Hintergrund: PauschPilot nimmt große Uploads nur von angemeldeten Unternehmern an, der
    eingebaute Webserver legt aber jede Anfrage bis 1 GB erst in eine temporäre Datei, bevor PauschPilot sie prüft.
- **Überwachung** (z. B. Uptime Kuma): HTTP-Monitor auf `http://<Adresse des Servers>:8091/health`
  (antwortet mit `ok`; antwortet die Datenbank nicht, kommt Status 503).
- **Dashboard** (z. B. Dashy): Link auf die Adresse oben eintragen.
- Port belegt? In der `docker-compose.yml` die linke Zahl bei `8091:8000` ändern.
- **Testsystem daneben:** Für ein zweites PauschPilot zum Ausprobieren einen weiteren Ordner anlegen (z. B.
  `pauschpilot-test`) und eine Kopie der `docker-compose.yml` hineinlegen. Darin ändern: bei `container_name` eigene
  Namen (z. B. `pauschpilot-test-code` und `pauschpilot-test`), bei `ports` eine andere linke Zahl (z. B. `8092:8000`)
  und die Zeile `RK_INSTANZ: "Test"` aktivieren. Das Testsystem hat eigene Daten und zeigt oben ein gelbes Band mit
  „Test“. Die Anmeldungen der beiden kommen sich im Browser nicht in die Quere, auch wenn sie unter derselben
  Adresse laufen. Echte Daten zum Testen: im Hauptsystem unter **Sicherung und Protokoll** eine Sicherung
  herunterladen und im Testsystem wiederherstellen.
- **Eigene Kopie auf einem privaten Git-Server** (Forgejo, Gitea, GitLab …): in der `docker-compose.yml` bei
  `GIT_REPO` deren Adresse eintragen, dazu bei `GIT_BENUTZER` und `GIT_TOKEN` einen Zugangstoken mit Leserecht.

### Ohne Server: auf einem Windows-PC (nur für dich)

Für eine einzelne Person gibt es PauschPilot als **Windows-App** für Windows 10 und 11 (64 Bit), mit Setup
(`PauschPilot-Setup-X.Y.Z.exe`). Python und alle Pakete sind enthalten; Docker und Adminrechte braucht es nicht.

1. `PauschPilot-Setup-X.Y.Z.exe` ausführen. Installiert wird nur für dich nach `%LOCALAPPDATA%\Programs\PauschPilot`,
   mit Eintrag im Startmenü und auf Wunsch einer Verknüpfung auf dem Desktop.
2. **PauschPilot** im Startmenü starten. PauschPilot öffnet sich in einem eigenen Fenster (ohne Browser). Beim ersten
   Start trägst du dort deinen Namen ein – ein Passwort brauchst du nicht (siehe unten). Ein weiterer Start holt das
   offene Fenster nach vorn.
3. PDFs und Belegfotos öffnen sich in einem weiteren Fenster, Downloads (DATEV, Sicherung) fragen nach dem
   Speicherort, Links zu anderen Seiten öffnen den Browser. Fenster schließen beendet PauschPilot. Meldungen seit dem
   letzten Start stehen in `pauschpilot.log` im Datenordner.
4. Deinstallieren über die Windows-Einstellungen unter „Apps“. Die Daten bleiben dabei erhalten.

Das Fenster zeichnet die **Microsoft Edge WebView2 Runtime**, die zu Windows 11 gehört und auf Windows 10 fast immer
vorhanden ist (sonst kostenlos bei Microsoft). Fehlt sie, öffnet sich PauschPilot im Browser, und ein Symbol unten
rechts an der Uhr zeigt **Datenordner öffnen** und **Beenden**.

**Bisher mit dem ZIP?** Das Windows-Paket zum Entpacken (`pauschpilot-X.Y.Z-windows.zip`) gab es bis Version 1.20.0,
seit 2.0.0 gibt es nur noch das Setup. Zum Umsteigen das schwarze Fenster von PauschPilot schließen, das Setup
ausführen und den alten entpackten Ordner löschen. Die Windows-App nutzt denselben Datenordner – Reisen, Abrechnungen
und Einstellungen sind sofort da. Hast du im ZIP Mitarbeiter angelegt: Benutzerverwaltung und Freigabe gibt es auf
einem einzelnen PC nicht mehr (siehe unten). Dafür die Sicherung herunterladen und auf einem Server (Docker)
wiederherstellen – dort ist alles wieder da. Kennst du das Passwort von `admin` nicht, hilft Abschnitt 10.

So ist es eingerichtet:
- PauschPilot ist nur an diesem PC erreichbar (`http://127.0.0.1:8091`; ist der Port belegt, der nächste freie bis
  8100), nicht im Netzwerk und nicht vom Handy aus. Es nimmt nur Anfragen an, die genau an diese Adresse gehen.
- **Kein Passwort:** Jeder Start öffnet PauschPilot über einen Start-Link mit einem neuen, zufälligen Schlüssel. Der
  meldet das Konto `admin` an – Passwort und Zwei-Faktor-Code braucht es dafür nicht. Den Schlüssel kennt nur, wer
  PauschPilot unter diesem Windows-Konto gestartet hat; die Daten schützt also die Anmeldung an Windows.
- **Nur für dich:** Benutzerverwaltung, Abmelden, die Seite „Freigabe“ (für Reisen von Mitarbeitern), der Reiter
  „Mitarbeiter“ in der Statistik und die Hinweise zu Passwort, Zwei-Faktor-Anmeldung und Rollen sind ausgeblendet.
  Deine eigenen Reisen brauchen keine Freigabe – die Abrechnung schreibt sie fest. Sollen auch Mitarbeiter Reisen erfassen, läuft
  PauschPilot auf einem Server (Docker, siehe oben).
- Die Daten liegen getrennt vom Programm in `%LOCALAPPDATA%\PauschPilot`. Eine andere Stelle wählt die
  Umgebungsvariable `RK_DATEN`. Sicherung, Wiederherstellung und alle Regeln sind dieselben wie auf dem Server.
- Windows kann beim Ausführen des Setups warnen, weil es nicht digital signiert ist („Weitere Informationen“ →
  „Trotzdem ausführen“).
- Das Setup enthält Python für Windows von python-build-standalone in derselben Version wie im Container; die
  Lizenztexte liegen im Ordner `Lizenzen`. Gebaut wird es mit `python windows/paket_bauen.py` (braucht mingw-w64 und
  NSIS; Details im Kopf der Datei). Den Start übernimmt `start_lokal.py --app` über `PauschPilot.exe`
  (`windows/starter.c`), mit dem Fenster aus `rk/fenster.py` (pywebview, Pakete in `windows/requirements-app.txt`,
  nur im Setup) und der Steuerung aus `rk/infobereich.py`. Ohne `--app` startet `python start_lokal.py` PauschPilot
  direkt aus dem Quellcode im Browser – zum Entwickeln und Ausprobieren, auch unter Linux und macOS.

## 2. Erste Einrichtung in der App

Oben rechts sitzt das Konto-Menü (Kreis mit deinen Initialen). Dort trennt PauschPilot wie übliche
Web-Anwendungen zwischen **Persönlich** (Profil und Passwort) und **System** (Systemeinstellungen, Benutzer,
Pauschalen, Sicherung – nur für Unternehmer). Ganz unten stehen „Über PauschPilot“ und „Abmelden“.

Links neben dem Konto-Menü führt **Hilfe** zu einer Seite, die alle Bereiche erklärt – zugeschnitten auf die Rolle
der angemeldeten Person, mit Suchfeld, den geltenden Beträgen und häufigen Fragen. Gib den Link ruhig deinen
Mitarbeitern beim Anlegen des Zugangs mit.

Zuerst unter **Profil und Passwort** deinen Namen und deinen Steuersatz (für die Statistik) eintragen. Dort
kannst du auch die **Zwei-Faktor-Anmeldung** einschalten und deine **Unterschrift** hinterlegen (siehe Abschnitt 10
und 5). Dann unter **Systemeinstellungen**:

1. Unter **Firma** Firmenname und Anschrift eintragen und das Firmenlogo hochladen – einmal für die
   Kopfzeile (helle Fassung für den dunkelblauen Hintergrund) und einmal für die PDF-Abrechnung (normale
   Fassung). Ein Logo darf höchstens 2 MB groß sein und höchstens 16 Megapixel haben (z. B. 4.000 × 4.000 Pixel).
2. **Abrechnungsart** wählen:
   - *Unternehmer bzw. Gesellschafter* (Einzelunternehmen, Kommanditist einer GmbH & Co. KG …) → Betriebsausgaben,
     Standardkonten SKR 03 **4674** / SKR 04 **6674**.
   - *Angestellter Geschäftsführer* (GmbH zahlt dir die Pauschalen steuerfrei) → Konten 4664 / 6664,
     zusätzlich sind Übernachtungspauschalen möglich.
3. **Kontenrahmen** (SKR 03 oder 04) wählen und auf „Standardkonten eintragen“ klicken – einmal für die
   Reisen der Unternehmer und einmal für die Reisen der Mitarbeiter (SKR 03 4664 / 4668 / 4666 gegen 1200,
   SKR 04 6664 / 6668 / 6660 gegen 1800).
4. **DATEV:** Berater- und Mandantennummer eintragen – beides bekommst du von deinem Steuerberater.
   Ohne diese Nummern lässt sich die CSV in DATEV nicht einlesen; PauschPilot setzt dann keine Ersatznummer ein,
   sondern lässt die Felder leer und weist unter „Abrechnung“ darauf hin. Eine Abrechnung über zwei
   Wirtschaftsjahre lässt sich nicht erstellen (der Buchungsstapel wäre ungültig). Zeichen, die DATEV nicht kennt,
   werden umgeschrieben (z. B. „Łódź“ → „Lódz“).
5. **Farben** (optional): eine Vorlage wählen oder Kopfzeile, Akzent- und Zweitfarbe selbst festlegen, z. B. in
   den Firmenfarben. Die Wirkung siehst du sofort; PauschPilot lehnt Farben ab, mit denen Schrift schlecht lesbar
   wäre, und schlägt eine passende Variante vor. Die Zweitfarbe färbt auch die Überschriften neuer PDFs.
   Warnhinweise, Diagramme und die Tagesmarkierungen behalten ihre festen Farben.

**Tipp:** Schick deinem Steuerberater einmal die erste Abrechnung und frag, ob die Konten und das
Gegenkonto so passen und ob er lieber eine Buchung je Reise oder eine Sammelbuchung je Monat möchte.

## 3. Benutzer und Rollen

(Nur auf dem Server – ohne Server unter Windows arbeitet nur eine Person mit dem Konto `admin`.)

Selbst registrieren kann sich niemand. Neue Zugänge legst du im Konto-Menü unter **Benutzer** an: Name,
Benutzername, Rolle und ein Startpasswort, das du persönlich weitergibst. Bei der ersten Anmeldung muss die
Person ein eigenes Passwort festlegen.

| | Nutzer (Mitarbeiter) | Assistenz | Unternehmer |
|---|---|---|---|
| Eigene Reisen erfassen, ändern, löschen (solange Entwurf), festschreiben | ja | ja | ja |
| Festgeschriebene eigene Reise stornieren (bis zur Freigabe), Kopie erstellen | ja | ja | ja |
| Festgeschriebene Reisen anderer Mitarbeiter sehen, freigeben oder stornieren | – | ja, nie die eigenen | ja |
| Entwürfe anderer und Reisen der Unternehmer sehen, für andere erfassen | – | – | ja |
| Abrechnung erstellen (PDF + DATEV), Abrechnung stornieren, Erstattung vermerken | – | – | ja |
| PDF der eigenen Abrechnungen | ja | ja | ja (alle) |
| Statistik | eigene, ohne Steuerersparnis | eigene, ohne Steuerersparnis | eigene mit Steuerersparnis, zusätzlich Reiter „Mitarbeiter“ |
| Systemeinstellungen, Benutzer, Pauschalen, Sicherung | – | – | ja |

**Assistenz:** Mit dieser Rolle gibst du das Freigeben an eine vertraute Person ab, z. B. die Büroleitung. Sie ist
selbst Mitarbeiterin (steuerfreie Erstattung, Mitarbeiterkonten) und arbeitet unter **Freigabe** die festgeschriebenen
Reisen der anderen ab. Ihre eigenen Reisen gibt sie nie selbst frei (Vier-Augen-Prinzip): Das macht ein Unternehmer
oder eine andere Assistenz, falls es mehrere gibt. Im Verlauf jeder Reise steht, wer sie freigegeben hat, z. B.
„von Anna Assistent (Assistenz)“. Du kannst weiterhin selbst freigeben.

- Reisen von Mitarbeitern (Rollen Nutzer und Assistenz) werden als **steuerfreie Erstattung** (§ 3 Nr. 16 EStG) abgerechnet, auf die
  Mitarbeiterkonten gebucht, und Übernachtungspauschalen sind möglich. Im Buchungstext steht der Name
  (z. B. „VMA E. Musterfrau Paris …“), das PDF hat eine zweite Unterschriftszeile für den Arbeitgeber und listet
  jede pauschale Übernachtung mit Land und Betrag.
- Jede Abrechnung gilt für **eine Person**. Als Unternehmer wählst du unter „Abrechnung“ oben, für wen.
- Überschneidungen und die Dreimonatsfrist prüft PauschPilot je Person.
- Wer gegangen ist, wird **deaktiviert** (Haken „Zugang aktiv“ entfernen). Die Reisen bleiben erhalten.
  Löschen geht nur bei Benutzern, die noch keine Reisen, Abrechnungen oder Belege haben und nichts freigegeben oder
  storniert haben. Der Benutzername eines gelöschten Benutzers wird nicht neu vergeben – so bleibt im Protokoll und
  im Verlauf immer eindeutig, wer etwas getan hat.
- Es bleibt immer mindestens ein aktiver Unternehmer; die eigene Rolle kann man nicht ändern.
- Wer die Zwei-Faktor-Anmeldung eingeschaltet hat, ist in der Benutzerliste mit **2FA** markiert. Hat jemand sein
  Handy und alle Wiederherstellungscodes verloren, setzt du sie unter **Benutzer** → Bearbeiten zurück.
- Ob jemand eine Unterschrift hinterlegt hat, steht beim Bearbeiten des Benutzers. Hochladen und löschen kann
  sie nur die Person selbst; sehen kann sie niemand sonst – sie erscheint nur auf den Abrechnungen.
- Im Protokoll unter „Sicherung und Protokoll“ steht bei jeder Änderung, wer sie gemacht hat. Darunter steht eine
  eigene Liste der Anmeldungen: erfolgreich und fehlgeschlagen (falsches Passwort, falscher Zwei-Faktor-Code,
  unbekannter Benutzername, nicht freigeschaltetes Microsoft-Konto), jeweils mit Weg und Adresse. Einen unbekannten
  Benutzernamen speichert PauschPilot nicht, weil dort oft versehentlich das Passwort steht. Anmeldungen werden nach
  12 Monaten gelöscht; Sperren nach zu vielen Fehlversuchen und alle Änderungen bleiben.

## 4. Ablauf einer Reise (Ampel)

Jede Reise hat einen Status, den eine kleine Ampel anzeigt – in der Reiseliste, auf der Reise-Seite und unter „Abrechnung“:

| Ampel | Status | Was geht |
|---|---|---|
| rot | **Entwurf** | ändern, löschen, festschreiben |
| gelb | **Festgeschrieben** – wartet auf Freigabe | nicht mehr änderbar; stornieren oder Kopie erstellen. Führungskraft oder Assistenz gibt frei oder storniert (mit Grund). |
| grün | **Freigegeben** – zur Erstattung | Führungskraft vermerkt die Erstattung, nimmt die Reise in die Abrechnung oder storniert sie |
| grün | **Erstattet** | fertig |
| aus | **Storniert** | zählt nirgends mehr, bleibt aber im Verlauf; „Kopie erstellen“ legt eine korrigierte Fassung an |

- **Mitarbeiter** speichern ihre Reise als Entwurf und schreiben sie fest („Speichern und festschreiben“ auf der
  Reise-Seite oder gesammelt unter „Abrechnung“ → „Entwürfe festschreiben“). Ist eine festgeschriebene Reise falsch,
  stornieren sie sie und schreiben eine korrigierte Kopie fest.
- **Freigabe:** Unternehmer und Assistenz sehen im Menü **Freigabe** (mit Zähler) alle wartenden Reisen, nach Person
  sortiert – mit „Freigeben“ oder „Stornieren …“ je Reise und „Alle freigeben“ je Person. Darunter stehen die
  zuletzt getroffenen Entscheidungen. Unternehmer finden dieselben Knöpfe auch unter „Abrechnung“ bei der gewählten
  Person, und in der Reiseliste zeigt der Monatskopf „n zur Freigabe“.
- Freigegebene Reisen kommen danach in die **Abrechnung** für den Steuerberater (PDF + DATEV).
- **Eigene Reisen** der Unternehmer brauchen keine Freigabe: Sie kommen direkt in die Abrechnung und werden dabei
  festgeschrieben und freigegeben.
- Jeder Schritt steht im Verlauf der Reise und im Protokoll – mit Datum und Benutzer.

## 5. So arbeitest du damit

**Nach jeder Reise** (geht auch am Handy über VPN):
„Neue Reise erfassen“ → Beginn und Ende (ab Verlassen der Wohnung bzw. des Büros), Ort, Land, Anlass.
Zu einem bekannten Ort im Ausland stellt PauschPilot das Land selbst ein und sagt es dir (mit „Rückgängig“); gibt es
den Ort in mehreren Ländern, wählst du es per Knopf (siehe „Land passend zum Ort“ in Abschnitt 6).
Die App zeigt sofort jeden Tag mit Pauschale. Mahlzeiten hakst du je Tag an: Bei Mitarbeitern (und beim angestellten
Geschäftsführer) kürzt eine vom Arbeitgeber gestellte oder veranlasste Mahlzeit die Pauschale automatisch, zum Beispiel
das Hotelfrühstück auf Firmenrechnung. Hat der Mitarbeiter für eine gestellte Mahlzeit selbst etwas bezahlt
(Zuzahlung), trägt er den Betrag im Feld unter dem Haken ein: Er mindert die Kürzung dieser Mahlzeit. Bei Unternehmern
kürzt keine Mahlzeit; PauschPilot nennt dann den Betrag, der aus einer Hotelrechnung als Verpflegung herauszurechnen
ist. Kilometer mit dem eigenen Pkw sind optional.

**Hinweise (i):** Hinter jedem Eingabefeld steht ein (i). Antippen oder mit der Maus darauf zeigen erklärt kurz, was in
das Feld gehört – wo es auf die Rolle ankommt, passend für Mitarbeiter oder Unternehmer. Jede Person kann die Hinweise
im Profil ausschalten; neu angelegte Benutzer haben sie eingeschaltet. Alle Texte stehen in `rk/tipps.py`.

**Grenzfälle:** Bei einer Rückkehr genau um 0:00 Uhr nach mehreren Tagen und bei einer Reise über mehr als zwei
Kalendertage ohne Übernachtung rechnet PauschPilot nach der naheliegenden Auslegung, die aber nicht abschließend
geklärt ist. Beim Speichern erscheint dann ein Hinweisfenster: Mitarbeiter sollen die Reise vor dem Festschreiben mit
ihrem Vorgesetzten absprechen, Unternehmer mit ihrem Steuerberater. Der Hinweis steht auch bei der Freigabe und im PDF.

**Einmal im Monat:**
„Abrechnung“ → Person und Monat wählen → Reisen „Zur Freigabe“ prüfen → Ort und Datum eintragen und die
Unterschriften wählen → „PDF-Vorschau ansehen“ → „Abrechnung erstellen“ → „beides als ZIP“ herunterladen und an
den Steuerberater geben (DATEV Unternehmen online oder E-Mail). In die Abrechnung kommen bei Mitarbeitern nur
freigegebene Reisen.

**Ganz ohne Papier:** Lädt jede Person im Profil unter **Unterschrift** ein Foto oder einen Scan ihrer
Unterschrift hoch (PNG oder JPG; PauschPilot schneidet den Rand ab und macht den Hintergrund durchsichtig),
druckt PauschPilot beim Erstellen auf Wunsch Ort, Datum und Unterschrift ins PDF. Bei Mitarbeitern kommen beide
Unterschriften hinein: die der reisenden Person und deine als Arbeitgeber. Den Ort schlägt PauschPilot vor (zuletzt
benutzter Ort, sonst der Ort der Firma), das Datum ist heute; es darf nicht vor dem Ende der letzten Reise liegen.
Das fertige PDF digital ablegen (z. B. in Paperless). Ohne diese Angaben bleiben die Felder frei – dann das PDF wie
bisher ausdrucken, unterschreiben und zu den Belegen nehmen. Eine Unterschrift kommt nur in die Abrechnung, wenn
die Person beim Hochladen zugestimmt hat. Mit „Zustimmung zurückziehen und Unterschrift löschen“ im Profil ist sie
wieder weg; bereits erstellte Abrechnungen behalten sie. Für eine neue Unterschrift erst die alte löschen.

**Storno einer Abrechnung:** Ist doch ein Fehler drin, die Abrechnung stornieren. Sie bleibt mit dem Vermerk
„storniert“ im Verlauf; ihr PDF bekommt ein STORNIERT-Wasserzeichen (das Original bleibt unverändert gespeichert),
und es entsteht eine **DATEV-Storno-Datei**, die die ursprünglichen Buchungen wieder aufhebt, falls der
Steuerberater sie schon gebucht hatte. Reisen von Mitarbeitern bleiben danach freigegeben (fehlerhafte einzeln
stornieren), deine eigenen Reisen werden wieder Entwürfe; ein Erstattungsvermerk daran wird zurückgenommen.
Maßgebend ist, wie die Abrechnung damals erstellt wurde – nicht die heutige Rolle der Person.

**Löschen:** Nur Entwürfe, die noch nie festgeschrieben waren und nicht als erstattet vermerkt sind. Alles andere
bleibt dauerhaft erhalten (GoBD: der ursprüngliche Inhalt muss nachvollziehbar bleiben) und wird bei Bedarf storniert.
Die Nummer eines gelöschten Entwurfs wird nicht wieder vergeben.

**Storno und verrechnete Reisen:** War die stornierte oder gelöschte Reise am selben Tag mit einer schon
festgeschriebenen Reise verrechnet (Wechseltag, zusammengerechnete Stunden, Mahlzeiten), stimmt deren Ergebnis
nicht mehr. PauschPilot warnt sofort und zeigt an der festgeschriebenen Reise einen Hinweis – bis eine korrigierte
Kopie die stornierte Reise ersetzt oder die festgeschriebene Reise storniert und als Kopie neu erfasst ist.

**Erstattung vom Firmenkonto:** unter „Abrechnung“ (je Reise und je Abrechnung) und auf der Seite einer
freigegebenen Reise („Als erstattet vermerken“). Oben unter „Abrechnung“ steht, wie viel für die gewählte Person
noch nicht erstattet ist. Der Haken einer Abrechnung vermerkt alle ihre Reisen auf einmal (bei einzelnen schon
erstatteten steht „teilweise“). Mitarbeiter-Reisen lassen sich erst nach der Freigabe als erstattet vermerken.
Den Haken setzen nur Unternehmer; Mitarbeiter sehen den Stand an der Ampel („Erstattet“).

**App auf dem Home-Bildschirm (iPhone, iPad):** Dort öffnen sich PDFs, Fotos und Downloads in einer eigenen Ansicht
mit „Zurück“ und „Teilen / Sichern“ (iOS würde sie sonst im App-Fenster ohne Rückweg öffnen und eingebettet nur die
erste Seite zeigen). Die Seiten zeigt pdf.js von Mozilla (Apache-2.0), das in der App liegt (`rk/static/pdfjs`, holen und
aktualisieren mit `werkzeuge/pdfjs_holen.py`). Im normalen Browser, auf Android und am PC bleibt alles wie bisher.

**Nicht gespeichert?** Wer eine Eingabeseite (Reise, Bewirtungsbeleg, Profil, Einstellungen …) mit ungespeicherten
Änderungen verlassen will – über das Menü, einen Link, „Abmelden“ oder ein anderes Formular –, wird gefragt, ob die
Eingaben verloren gehen sollen. Bei „Zurück“, Neu laden und Tab schließen fragt der Browser mit seinem eigenen Text
(manche Browser am Handy fragen dabei nicht). Das gilt auch, wenn die Seite nach dem Speichern mit einer Fehlermeldung
zurückkommt: Gespeichert ist dann noch nichts. In der Windows-App fragt das Schließen des Fensters nicht nach.

**Personenauswahl:** Über die Auswahl neben der Jahreszahl siehst du die Reisen einzelner Mitarbeiter oder aller.
PauschPilot merkt sich die Auswahl: Nach „Zurück“, nach dem Speichern und beim Wechsel zwischen Reisen und
Abrechnung bleibt die gewählte Person eingestellt. (Buchhalterisch ist die Überweisung an dich bei der
Unternehmer-Variante eine Privatentnahme – im Zweifel mit dem Steuerberater abstimmen.)

**Statistik:** Unter „Statistik“ siehst du je Jahr – bzw. je Wirtschaftsjahr, wenn es laut Einstellungen nicht im
Januar beginnt (z. B. „2026/27“ für Juli 2026 bis Juni 2027; dann lässt sich oben auf das Kalenderjahr umschalten) –
die Pauschalen pro Monat, Reisetage nach Art,
deine häufigsten Reiseziele und Länder – und als Unternehmer, wie viel Steuern du dir durch die Pauschalen
sparst („nicht dem Finanzamt geschenkt“). Dafür im Profil deinen Steuersatz eintragen (Grenzsteuersatz,
Standard 40 %); das Ergebnis ist eine Schätzung. Darunter stehen die Bewirtungen: Bewirtungskosten mit
Trinkgeld (in Euro), Personen am Tisch, Durchschnitt je Person, Kosten je Monat und die häufigsten Lokale;
stornierte Belege zählen nicht mit. Der Reiter **Mitarbeiter** fasst die Reisen und Bewirtungen aller
Mitarbeiter zusammen, mit Summe, offenen Erstattungen und einer Rangliste je Person.

### Am Handy

PauschPilot läuft im Browser des Handys – eine App aus dem App Store oder von Google Play braucht es nicht. Mit einem
Symbol auf dem Startbildschirm öffnet es sich wie eine App:

- **iPhone:** PauschPilot in Safari öffnen → **Teilen** (bei neueren iOS-Versionen zuerst „…“) → **Zum Home-Bildschirm**.
- **Android:** PauschPilot in Chrome öffnen → Menü (drei Punkte) → **Zum Startbildschirm hinzufügen** bzw. **App installieren**.

Das Handy muss den Server erreichen: im Firmen-WLAN direkt, unterwegs meist über VPN. Ist der Server nicht erreichbar,
zeigt PauschPilot die Seite „Keine Verbindung“ statt der Fehlerseite des Browsers. Im eigenen App-Fenster und mit dieser
Seite klappt das nur über eine `https://`-Adresse (siehe Abschnitt 1, „Eigene Adresse mit HTTPS“); über `http://`
funktioniert alles wie bisher im Browser. Auf dem Handy speichert PauschPilot dafür nur die Seite „Keine Verbindung“ und
ihr Aussehen – keine Reisen, Belege oder Namen. Bei Bewirtungsbelegen öffnet **Rechnung fotografieren** direkt die Kamera.
In der Windows-App gibt es das alles nicht; sie läuft nur an dem einen PC.

### Bewirtungsbelege

Für Restaurantrechnungen ohne Vordruck für Bewirtungen (oft im Ausland, aber auch bei vielen Kassenbons) erstellst du
unter **Bewirtung** den Eigenbeleg nach § 4 Abs. 5 Satz 1 Nr. 2 EStG:

1. **Neuer Bewirtungsbeleg** → Foto der Rechnung (am Handy mit **Rechnung fotografieren**) oder PDF wählen – am PC auch
   per Ziehen und Fallenlassen in den Abschnitt „Rechnung“ –, dazu Tag, Lokal mit Anschrift, Land, die bewirteten
   Personen (je Zeile „Name, Firma“), Anlass, Rechnungsbetrag, Trinkgeld mit Nachweis und bei fremder Währung den
   Gesamtbetrag in Euro. Übernommen wird alles mit „Beleg speichern“; fehlt noch eine Pflichtangabe, hält PauschPilot
   das Speichern an, damit die gewählte Datei nicht verloren geht. Alle Dateifelder (auch Logo, Unterschrift,
   Pauschalen und Sicherung) nehmen Dateien per Ziehen an.
2. PauschPilot erkennt die Ränder des Belegs, zieht ihn gerade und macht ihn in Schwarzweiß gut lesbar. Unter
   **Ecken prüfen** ziehst du die vier Ecken bei Bedarf nach, drehst das Bild oder nimmst es in Farbe. Das Original
   bleibt unverändert gespeichert; **Original herunterladen** an jeder Anlage liefert es zurück (auch beim freigegebenen
   Beleg). Am besten liegt die Rechnung beim Fotografieren flach auf einem dunklen Untergrund.
   Mit **Angaben übernehmen** holst du Lokal, Anschrift, Tag, Rechnungsbetrag, Trinkgeld und Rechnungsnummer direkt
   vom Foto: Feld wählen, Zeile auf dem Foto antippen – oder mit der Maus einen Rahmen um einzelne Wörter ziehen. Das
   geht schon vor dem Speichern, gleich nach dem Auswählen des Fotos: PauschPilot zieht es dafür gerade, ohne es zu
   speichern; der erkannte Text kommt mit „Beleg speichern“ zur Anlage. Liegen die Ränder schief, erkennt die
   Texterkennung wenig: **Ränder korrigieren** im selben Fenster zeigt das Original mit den vier Ecken zum Ziehen (dazu
   „Ränder neu erkennen“, „Ganzes Bild“, drehen); danach wird neu erkannt. Vor dem Speichern gehen die korrigierten
   Ränder mit „Beleg speichern“ an die Anlage.
   Den Text erkennt dein Browser selbst (Tesseract.js, Deutsch und Englisch); das Foto geht an keinen fremden Dienst.
   Der erkannte Text wird mit dem Foto gespeichert; nach „Ecken prüfen“ mit anderen Ecken wird neu erkannt. Beim
   ersten Mal lädt der Browser die Texterkennung (einige MB).
3. **Festschreiben und unterschreiben** – das ist die elektronische Unterschrift der bewirtenden Person mit Datum und
   Uhrzeit. Eine im Profil hinterlegte Unterschrift kommt mit auf den Beleg. Danach ist er nicht mehr änderbar, nur
   noch stornierbar. Unterschreiben kann nur die Person, die bewirtet hat.
4. Belege von Mitarbeitern gibt ein Unternehmer oder die Assistenz unter **Freigabe** frei (die Assistenz nie ihre
   eigenen). Erst dann entsteht das PDF. Eigene Belege der Unternehmer sind mit dem Festschreiben fertig.
5. Das PDF – Seite 1 der Bewirtungsbeleg, danach die Rechnung und weitere Nachweise als Anlagen – lädst du in DATEV
   Unternehmen online hoch.

- Die Ampel funktioniert wie bei Reisen. Ein falscher Beleg wird storniert (mit Grund) und über „Kopie erstellen“
  korrigiert; die Kopie übernimmt auch die Fotos. Löschen geht nur bei Entwürfen, die nie festgeschrieben waren.
  Bei privat bezahlten Belegen vermerkt der Unternehmer die Erstattung.
- **Auf Dienstreise:** Wähl die Reise und die Mahlzeit. Bei Arbeitnehmern (Mitarbeiter, angestellter Geschäftsführer),
  die mitgegessen haben, kürzt das Essen die Verpflegungspauschale des Tages (Frühstück 20 %, Mittag- und Abendessen
  je 40 % des vollen Tagessatzes). Der Beleg zeigt, ob die Mahlzeit in der Reise angekreuzt ist, und kreuzt sie auf
  Knopfdruck an, solange die Reise ein Entwurf ist. Ist die Reise schon festgeschrieben, warnen Reise, Freigabe und
  Abrechnung, bis sie storniert und als Kopie korrigiert ist; der Beleg folgt der Kopie von selbst. Bei Unternehmern
  wird nicht gekürzt.
- **Ohne Foto der Rechnung** schreibst du die Belegnummer auf die Papierrechnung und bewahrst beides zusammen auf.
- **Die Rechnung selbst muss stimmen:** in Deutschland mit der Kasse erstellt, Speisen und Getränke einzeln, ab 250 €
  mit dem Namen der Firma. Der Bewirtungsbeleg ergänzt nur Anlass und Teilnehmer. Eine handschriftliche Rechnung
  erkennt das Finanzamt nur in Ausnahmefällen im Ausland an, mit Begründung.
- **Fotos im Format HEIC** (iPhone) kann PauschPilot nicht lesen: am iPhone unter Einstellungen → Kamera → Formate
  „Maximale Kompatibilität“ wählen.
- Grundlage ist das BMF-Schreiben vom 19.11.2025. Für digitale Belege verlangt das Finanzamt eine
  Verfahrensdokumentation; ob die Papierrechnung nach dem Foto weg darf, klärst du mit deinem Steuerberater.

## 6. Welche Regeln die App kennt

- Inland 2026: **14 €** bei mehr als 8 Stunden (eintägig) sowie für An- und Abreisetag, **28 €** je vollem Tag.
- Ausland: Länder- und Städtesätze aus den BMF-Schreiben **vom 05.12.2025** (gültig ab 01.01.2026) und
  **vom 22.12.2026** (gültig ab 01.01.2027). Beide Tabellen sind mitgeliefert.
  Nicht aufgeführte Länder bekommen den Satz für Luxemburg – außer den Ländern, die das BMF ausdrücklich zuordnet:
  Mikronesien bekommt den Satz der Philippinen, Antigua und Barbuda, Dominica, Grenada, Guyana, St. Kitts und Nevis, St. Lucia, St. Vincent und die Grenadinen sowie Suriname den Satz für Trinidad und Tobago.
  Diese Länder stehen mit in der Länderauswahl (eine eigene Zeile in der Tabelle hätte Vorrang).
- Jeder Reisetag rechnet mit der Tabelle seines Jahres – auch bei einer Reise über den Jahreswechsel. Benennt das BMF
  ein Land um (2027: Belarus, Slowakei und Tschechien statt Weißrussland, Slowakische Republik und Tschechische
  Republik), findet PauschPilot es in jedem Jahr unter dem dort gültigen Namen. Führt das BMF eine Stadt in einem Jahr
  nicht eigens (seit 2027: Paris, London, Athen, Riad, Djidda), gilt dort der Satz des Landes bzw. „im Übrigen“ – mit
  Hinweis am Reisetag. Die Länderauswahl im Reiseformular richtet sich nach dem Jahr, in dem die Reise beginnt, und
  wechselt mit dem Datum; das gewählte Land wird dabei auf den Eintrag gestellt, der in diesem Jahr gilt. Haben dort
  einzelne Orte des Landes einen eigenen Satz (2026 etwa Paris oder London), nennt ein Hinweis sie.
- Kürzung für Mahlzeiten, die der Arbeitgeber stellt oder veranlasst: Frühstück 20 %, Mittag- und Abendessen je 40 %
  des 24-Stunden-Satzes (im Ausland des jeweiligen Landes). Nie unter 0 €. Lädt ein Kunde ein, ohne dass der
  Arbeitgeber das veranlasst hat, wird nicht gekürzt.
- Zuzahlung (§ 9 Abs. 4a Satz 10 EStG): Was der Arbeitnehmer für eine gestellte Mahlzeit selbst zahlt, mindert die
  Kürzung genau dieser Mahlzeit, höchstens bis 0 €. Ein Rest mindert keine andere Mahlzeit (z. B. Mittagessen
  gestellt, 3,00 € selbst bezahlt: Kürzung 11,20 € − 3,00 € = 8,20 €). Der Betrag steht als Hinweis auf der Abrechnung.
- Unternehmer (Betriebsausgaben): Mahlzeiten kürzen die Pauschale nicht, auch keine Einladung durch Kunden
  (BMF-Schreiben vom 23.12.2014). Ist eine Mahlzeit in einer Hotelrechnung enthalten, wird sie dort mit denselben
  Prozentsätzen als Verpflegung herausgerechnet – PauschPilot zeigt den Betrag je Tag an. Auf der PDF-Abrechnung
  steht dafür oben ein roter Hinweis für den Steuerberater mit allen Tagen und der Summe.
- Eintägige Reise über Mitternacht ohne Übernachtung: Abwesenheit wird zusammengerechnet. Mahlzeiten an beiden
  Kalendertagen kürzen die eine Pauschale.
- Rückkehr genau um 0:00 Uhr: Der Tag davor zählt als voller Tag, der neue Kalendertag nicht mehr (Grenzfall,
  siehe Abschnitt 5).
- Mehr als zwei Kalendertage ohne Übernachtung (z. B. Nachtfahrt): voller Satz nur für Tage, an denen du von 0 bis
  24 Uhr unterwegs warst, die übrigen Tage nur bei mehr als 8 Stunden (Grenzfall, siehe Abschnitt 5).
- Mehrere Reisen derselben Person am selben Tag: Je Kalendertag gibt es nur eine Pauschale.
  - Eintägige Reisen: Die Zeiten werden zusammengerechnet, Überschneidungen zählen nur einmal. Erst mehr als
    8 Stunden ergeben die Pauschale.
  - Endet eine Reise an dem Tag, an dem die nächste beginnt, zählt nur der höhere Pauschbetrag.
  - Die Mahlzeiten aller Reisen dieses Tages kürzen die eine Pauschale, und zwar vom 24-Stunden-Satz des Landes, das
    für den Tag maßgebend ist – egal, bei welcher Reise die Mahlzeit angehakt ist (BMF-Schreiben vom 05.12.2025).
  - Überschneiden sich zwei Reisen zeitlich, zeigt PauschPilot einen Hinweis (oft ist eine Reise doppelt erfasst).
  - Festgeschriebene Reisen behalten ihre Beträge. Ist an einem Tag zu viel angesetzt, nennen alle Reisen dieses Tages
    den Betrag – auch wenn alle schon festgeschrieben sind, etwa aus einer älteren Version. Dann die genannten Reisen
    stornieren und als Kopie neu erfassen; die Kopien werden neu berechnet.
- Zeitumstellung: Am letzten Sonntag im März und im Oktober zählt die echte Zeit (eine Stunde weniger bzw. mehr
  als auf der Uhr). PauschPilot rechnet dabei mit den Tagen der Zeitumstellung in Deutschland (gilt in der ganzen EU).
- Eingaben: Datum und Uhrzeit sind Pflicht (eine leere Uhrzeit wird nicht mehr still zu 0:00 Uhr). Ziel und Kunde
  höchstens 120 Zeichen, Anlass 300, Notiz 1.000.
- Hinweise auf typische Eingabefehler (rechnen nichts um): „Deutschland“ am Rückreisetag einer Auslandsreise (dort
  gilt der Satz des letzten Tätigkeitsorts im Ausland), eine Reise über Mitternacht mit Übernachtung, die höchstens
  8 Stunden dauert, und „Frühstück im Hotelpreis“ zusammen mit einer Übernachtungspauschale.
- Übernachtungspauschalen (Übernachtung ohne Hotelrechnung) nur bei Erstattung an Arbeitnehmer (Mitarbeiter,
  angestellter Geschäftsführer). Jede Nacht wird in der Tagestabelle in der Spalte „Nacht“ angehakt und bekommt den
  Satz des Landes, in dem übernachtet wurde (Inland 20 €, Ausland laut BMF-Tabelle). Nicht, wenn die Unterkunft – auch über einen
  Kunden – kostenlos gestellt wurde, und nicht für Nächte im Fahrzeug.
- **Land passend zum Ort:** PauschPilot kennt alle Orte ab 5.000 Einwohnern weltweit, mit deutschen und anderen
  Schreibweisen (Mailand, Pressburg, København). Passt das gewählte Land nicht zum Reiseziel, stellt es das passende
  ein und zeigt einen Hinweis mit „Rückgängig“ – auch Städte mit eigenem Satz (Mailand, Las Palmas mit dem Satz für
  die Kanarischen Inseln, Brooklyn mit dem für New York City; bei Reisen bis 2026 auch Versailles mit dem Satz für
  Paris und die Departements 77, 78, 91 bis 95). Gibt es den Ort in mehreren Ländern (Valencia: Spanien oder Venezuela), wählst du per Knopf;
  danach zählt das Land der letzten Reise an diesen Ort, solange das Verzeichnis nicht widerspricht. Orte in Ländern
  ohne eigenen Satz bekommen den Satz für Luxemburg, Überseegebiete den ihres Mutterlands. Passen Ort und Land beim
  Speichern nicht zusammen, fragt ein Fenster nach. Mit „Land je Tag“ ändert PauschPilot nichts von selbst. Es ist
  nur ein Vorschlag: Gerechnet wird mit dem Land im Formular. Das Verzeichnis (`rk/daten/orte.csv.gz`, etwa 2 MB)
  lädt beim ersten Gebrauch und braucht dann rund 40 MB Arbeitsspeicher; erzeugt wird es mit
  `python werkzeuge/orte_erzeugen.py cities5000.txt` aus der Städteliste von GeoNames.
- Mehrere Länder auf einer Reise: Land je Tag wählbar (maßgeblich ist der Ort, der vor 24 Uhr zuletzt
  erreicht wurde; am Rückreisetag der letzte Tätigkeitsort im Ausland).
- Flug- und Schiffsreisen (R 9.6 Abs. 3 LStR) wählst du über „Land je Tag“ von Hand: Ein Land gilt mit der Landung
  als erreicht, eine Zwischenlandung nur, wenn dort eine Übernachtung nötig ist; dauert ein Flug mehr als zwei Kalendertage, gilt für die Tage dazwischen der Satz für Österreich.
  Auf einem Schiff gilt der Satz für Luxemburg, an den Tagen der Ein- und Ausschiffung der des Hafenorts; für das
  Personal deutscher Staatsschiffe und von Handelsschiffen unter deutscher Flagge auf hoher See an Bord der Inlandssatz.
- Kilometerpauschale eigener Pkw: 0,30 €/km (einstellbar; mehr ist nur mit Nachweis der Gesamtkosten steuerfrei).
- **Dreimonatsfrist:** Nach drei Monaten regelmäßiger Tätigkeit am selben Ort (mindestens drei Tage pro Woche) gibt
  es keine Pauschale mehr, bis die Tätigkeit dort mindestens vier Wochen unterbrochen war. PauschPilot prüft das je
  Tag – auch bei einer einzelnen langen Reise und bei Reisen über das Fristende hinweg –, markiert die betroffenen
  Tage und nennt im Hinweis zur Reise Anzahl und Betrag. Festgeschriebene Reisen zählen mit und bekommen den Hinweis
  ebenfalls (ihr Betrag bleibt). Es kürzt aber nicht selbst – das bitte mit dem Steuerberater klären. „Derselbe Ort“
  ist dasselbe Reiseziel (Groß-/Kleinschreibung egal).

- **Bewirtungsbelege:** Pflichtangaben nach § 4 Abs. 5 Satz 1 Nr. 2 EStG (Ort, Tag, Teilnehmer, Anlass, Höhe) und
  digitaler Eigenbeleg nach dem BMF-Schreiben vom 19.11.2025: elektronische Unterschrift mit Zeitpunkt, keine
  Änderung nach dem Festschreiben, Rechnung als Anlage im selben PDF. Hinweise bei zu allgemeinem Anlass, bei
  Trinkgeld ohne Nachweis und wenn die Bewirtung beim Festschreiben mehr als 14 Tage zurückliegt. Abziehbar sind
  70 % der angemessenen Kosten; das bucht der Steuerberater.

Nicht enthalten: Hotel-, Bahn- und Flugrechnungen. Die buchst du wie bisher mit Beleg (Vorsteuer!).

## 7. Pauschalen fürs nächste Jahr

Das BMF veröffentlicht die neuen Auslandssätze meist im Dezember. Die nächste Version von PauschPilot bringt sie mit
(aktuell: 2026 und 2027): Nach dem Aktualisieren steht die Tabelle fürs neue Jahr von selbst da, auch in einer
bestehenden Installation und nach dem Wiederherstellen einer älteren Sicherung. Im Protokoll steht dann „Pauschalen
mitgeliefert“. Eine Tabelle, die es für das Jahr schon gibt, bleibt unverändert – außer sie ist noch die unveränderte
Kopie des Vorjahres („Neues Jahr anlegen“, nichts angepasst); die wird durch die neuen Sätze ersetzt, selbst ergänzte
Länder bleiben stehen. Festgeschriebene Reisen behalten dabei wie immer ihren Stand. Weicht die Tabelle eines Jahres
von den mitgelieferten Sätzen ab, zeigt die Seite „Pauschalen“ das oben an und bietet „Mitgelieferte Sätze einsetzen“.

Wer nicht auf die neue Version warten will: im Konto-Menü unter **Pauschalen** die Import-Datei von pauschpilot.de
einlesen – oder „Neues Jahr anlegen“ (Kopie des Vorjahres) und die geänderten Werte anpassen.
Solange für ein Jahr keine Tabelle angelegt ist, rechnet die App mit dem Vorjahr und zeigt bei jeder Reise einen
Hinweis, auch im Inland.

Für Entwickler: Die Tabellen liegen in `rk/daten/pauschalen_<jahr>.csv`; ein neues Jahr wird in `rk/db.py` unter
`MITGELIEFERT` eingetragen (mit dem Datum des BMF-Schreibens). Umbenannte Länder stehen in `rk/berechnung.py` unter
`UMBENANNT`.

- **Import:** CSV mit Semikolon und den Spalten `Land;Ort;24h;An-/Abreisetag;Übernachtung;Hinweis` (Kopfzeile
  optional). Die Import-Datei fürs neue Jahr gibt es auf pauschpilot.de. PauschPilot prüft die ganze Datei, bevor es
  etwas ersetzt: Spaltenzahl, Kopfzeile, doppelte Länder und alle Beträge (nicht leer, 0 bis 1.000 €, An-/Abreisetag
  nicht höher als der 24-Stunden-Satz). Bei einem Fehler bleibt alles, wie es war, und die Meldung nennt die Zeile.
- **Export:** „Als CSV herunterladen“ liefert dasselbe Format für Excel (UTF-8 mit BOM); Felder mit Semikolon stehen in
  Anführungszeichen. Die Datei lässt sich unverändert wieder importieren.

## 8. Sicherung

Alle Daten liegen im Ordner `data` neben der `docker-compose.yml` (Datenbank mit Benutzern, Unterschriften und
Zwei-Faktor-Schlüsseln sowie alle erstellten PDFs/CSVs, im Unterordner `bewirtungen` die Bewirtungsbelege mit den
Fotos der Rechnungen). Die Originalfotos enthalten oft den Aufnahmeort. Behandle Sicherungen deshalb so vertraulich
wie Passwörter. Nimm diesen Ordner in die regelmäßige Datensicherung des Servers auf. Unter Windows (ohne Server)
liegen die Daten in `%LOCALAPPDATA%\PauschPilot` – lade dort die Sicherung regelmäßig herunter und leg sie woanders ab. Zusätzlich gibt es in der App im Konto-Menü unter **Sicherung und Protokoll** einen
Download als ZIP und die Wiederherstellung daraus.

Beim **Wiederherstellen** (ZIP bis 1 GB) prüft PauschPilot die Datei, bevor sich etwas ändert: Größe und Inhalt der
ZIP-Datei, eine unversehrte Datenbank ohne fremde Bestandteile (Trigger, Ansichten), Dateinamen ohne Ordnerangaben und
mindestens ein aktives Unternehmer-Konto. Vorbereitet wird in einem Arbeitsordner im Datenordner; erst dann tauscht
PauschPilot aus. Währenddessen zeigen andere Aufrufe kurz „Einen Moment bitte“, und geht beim Austausch etwas schief,
kommt der alte Stand zurück. Der Stand davor liegt zusätzlich als `vor_wiederherstellung_<Datum>.zip` im Datenordner.
Danach erhält die Installation einen neuen geheimen Schlüssel (`.geheimschluessel`): Alle sind abgemeldet, alte
Anmelde-Cookies gelten nicht mehr. Die Wiederherstellung steht mit den aktiven Unternehmer-Konten im Protokoll.
Spiel nur Sicherungen ein, die aus deiner eigenen Installation stammen.

## 9. Neue Version installieren

Neue Versionen von PauschPilot erscheinen auf GitHub. Jede Version ist getestet und bringt die Updates der
verwendeten Pakete gleich mit – darum musst du dich nicht selbst kümmern.

Um die neueste Version zu bekommen, das Projekt **stoppen** und wieder **starten** – in der Docker-Oberfläche des
Servers oder im Ordner mit `docker compose down` und danach `docker compose up -d`. Beim Start holt sich
PauschPilot die neueste Version. Deine Daten im Ordner `data` bleiben erhalten.

Welche Version läuft, steht in der App unter **Über PauschPilot** und im Protokoll des Containers
`pauschpilot-code` (Zeile „PauschPilot-Stand“).

**Auf eine Version festlegen (optional):** Mit `GIT_BRANCH: "main"` holt sich PauschPilot bei jedem Neustart die
neueste veröffentlichte Version. Wer selbst bestimmen will, wann aktualisiert wird, trägt stattdessen eine
Versionsmarke ein, z. B. `GIT_BRANCH: "v2.1.0"` (alle Marken stehen auf GitHub unter „Releases“). Dann bleibt es
bei genau dieser Version, bis du die Zeile änderst – auch ein Neustart holt nichts Neues. Vorteil: Eine neue
Version kommt nur, wenn du sie bewusst einträgst, etwa nach dem Lesen der Release-Notizen. Nachteil:
Sicherheitsupdates kommen erst an, wenn du die Nummer änderst. Zurück zum automatischen Weg: wieder `main`.

**Ohne Internet:** Ist GitHub beim Start nicht erreichbar oder antwortet nicht innerhalb von 30 Sekunden, startet
PauschPilot mit der zuletzt geladenen Version (Hinweis im Protokoll von `pauschpilot-code`). Nur der allererste
Start braucht Internet.

**Neue `docker-compose.yml`?** Deine eigene Compose-Datei läuft mit jeder neuen Version weiter, du musst sie
nicht ersetzen. Seit Version 1.20.0 kann die Vorlage aber mehr: Versionsmarken bei `GIT_BRANCH`, Start ohne
Internet, Zugangstoken für private Git-Server, die nicht mehr in der Adresse stehen, und zusätzliche
Schutzeinstellungen (`no-new-privileges`, abgeschaltete Container-Rechte). Wer das möchte, übernimmt die neue
Vorlage und trägt seine eigenen Werte (vor allem `RK_PASSWORT` und ggf. Port, `RK_PROXY`, `RK_HTTPS`) wieder ein.

**Unter Windows (ohne Server):** Sicherung herunterladen, dann das neue Setup ausführen – es beendet ein laufendes
PauschPilot vorher selbst. Die Daten in `%LOCALAPPDATA%\PauschPilot` bleiben erhalten. Bisher mit dem ZIP: siehe
Abschnitt 1, „Bisher mit dem ZIP?“.

**Python-Version wechseln:** In der `docker-compose.yml` bei `pauschpilot` das Image ändern (zum Beispiel
`python:3.14-slim` statt `python:3.12-slim`) und das Projekt neu starten. PauschPilot merkt den Wechsel und
installiert seine Pakete beim Start automatisch neu (braucht Internet, dauert ein bis zwei Minuten). Klappt das
nicht, steht im Protokoll des Containers `pauschpilot`, was zu tun ist – im Zweifel wieder `python:3.12-slim`
eintragen und neu starten. Deine Daten im Ordner `data` sind davon nie betroffen.

## 10. Passwort, Zwei-Faktor-Anmeldung und Anmeldung mit Microsoft

- Ändern: Konto-Menü oben rechts → **Profil und Passwort**. Danach gilt nur noch das neue Passwort; andere Geräte
  werden abgemeldet. Mit dem Augensymbol im Passwortfeld siehst du, was du getippt hast.
- Mitarbeiter hat es vergessen: Unter **Benutzer** → Bearbeiten ein neues Startpasswort vergeben.
- Du (admin) hast es vergessen: In der `docker-compose.yml` des Projekts die Zeile `RK_PASSWORT_ZURUECKSETZEN: "ja"`
  aktivieren (das `#` davor entfernen), Projekt neu starten und mit `admin` und dem Startpasswort (`RK_PASSWORT`)
  anmelden. Das Konto `admin` ist danach wieder aktiv und Unternehmer, eine Zwei-Faktor-Anmeldung des Kontos ist
  ausgeschaltet. Der Reset wirkt **einmal**: Bleibt die Zeile stehen, setzt ein weiterer Neustart nichts mehr
  zurück, aber PauschPilot zeigt Unternehmern oben ein rotes Band und schreibt eine Warnung ins Protokoll des
  Containers. Die Zeile also wieder auskommentieren und neu starten. Prüf danach unter **Benutzer**, ob du alle
  Unternehmer-Konten kennst.
- Unter Windows (ohne Server) braucht `admin` kein Passwort: Der Start meldet das Konto an (siehe Abschnitt 1,
  „Ohne Server“).

**Sperre nach Fehlversuchen:** Nach fünf falschen Passwörtern für einen Benutzernamen ist die Anmeldung von
diesem Rechner aus eine Minute gesperrt, danach bei jedem weiteren Fehlversuch doppelt so lange (höchstens eine
Stunde). Nach 20 Fehlversuchen von einem Rechner, egal mit welchem Benutzernamen, gilt die Sperre für alle
Benutzernamen dieses Rechners. Von anderen Rechnern aus geht die Anmeldung weiter. Jede Sperre steht im Protokoll.
Bei IPv6-Adressen zählt statt des einzelnen Rechners sein Netz (die ersten 64 Bit, in der Regel ein Anschluss).
Hinter einem Reverse Proxy dafür `RK_PROXY` setzen (siehe Abschnitt 1), sonst sieht PauschPilot alle Anmeldungen
als einen Rechner.

**Anmeldungen:** Jede Anmeldung bekommt ein zufälliges Kennzeichen, das im Anmelde-Cookie steht; in der Datenbank
liegt nur dessen Prüfsumme. Abmelden löscht es – eine Kopie des Cookies nützt danach nichts mehr. Passwortwechsel,
Deaktivieren, ein neues Passwort durch einen Unternehmer und das Zurücksetzen der Zwei-Faktor-Anmeldung beenden
alle Anmeldungen der Person. Im Profil steht, auf wie vielen anderen Geräten man noch angemeldet ist, mit dem Knopf
**Auf allen anderen Geräten abmelden**. Nach 30 Tagen ohne Nutzung läuft eine Anmeldung ab. Das Cookie heißt
`pauschpilot` (Testsystem: `pauschpilot-<Name>`, mit `RK_HTTPS`: `__Host-pauschpilot`).

**Zwei-Faktor-Anmeldung (freiwillig, je Person):** Im Profil unter **Zwei-Faktor-Anmeldung** einrichten: den
QR-Code mit einer Authenticator-App scannen (z. B. Google oder Microsoft Authenticator, Aegis, 2FAS oder ein
Passwortmanager mit Einmalcodes), den angezeigten Code und das Passwort eingeben. Danach fragt PauschPilot bei
jeder Anmeldung zusätzlich den sechsstelligen Code ab. Dazu gibt es zehn **Wiederherstellungscodes** für den
Notfall – sie werden nur einmal angezeigt, jeder gilt einmal. Nach fünf falschen Codes ist die Eingabe für fünf
Minuten gesperrt. Ein Testsystem (`RK_INSTANZ`) erscheint in der App als eigener Eintrag, z. B. „PauschPilot Test“.
Wichtig: Die Uhr des Servers muss stimmen (bei einem NAS ist die automatische Zeiteinstellung meist schon an).

**Anmeldung mit Microsoft (Entra ID, freiwillig):** Wer in der Firma mit Microsoft 365 arbeitet, kann sich mit dem
Microsoft-Arbeitskonto anmelden. Voraussetzung ist die eigene Adresse mit HTTPS (Abschnitt 1) – Microsoft leitet
nach der Anmeldung nur an `https://`-Adressen zurück. Einrichten:
1. Im Microsoft Entra Admin Center unter **App-Registrierungen** → **Neue Registrierung**: Name z. B. „PauschPilot“,
   Kontotyp **Nur Konten in diesem Organisationsverzeichnis**, Umleitungs-URI Plattform **Web** mit
   `https://<deine PauschPilot-Adresse>/anmelden/microsoft` (genau so; PauschPilot zeigt sie unter **Benutzer** an).
2. Unter **Zertifikate & Geheimnisse** einen neuen geheimen Clientschlüssel anlegen und den **Wert** sofort kopieren
   (er wird nur einmal angezeigt). Das Ablaufdatum notieren – danach einen neuen anlegen und eintragen.
3. In der `docker-compose.yml` des Servers die Zeilen `RK_ENTRA_TENANT` (Verzeichnis-ID/Mandant, steht auf der
   Übersichtsseite der Registrierung), `RK_ENTRA_CLIENT_ID` (Anwendungs-ID) und `RK_ENTRA_SECRET` (Wert des
   Schlüssels) aktivieren und ausfüllen, dann das Projekt neu starten. Stimmt die automatisch ermittelte Adresse
   hinter dem Proxy nicht, zusätzlich `RK_ADRESSE` setzen (z. B. `https://pauschpilot.meine-firma.de`).
   Die Datei mit dem Schlüssel gehört nicht in ein Git-Repository und nicht in fremde Hände.
4. In PauschPilot unter **Benutzer** bei jeder Person ihre Microsoft-Adresse eintragen und wählen: **mit Microsoft
   und Passwort** oder **nur mit Microsoft** (dann gibt es kein PauschPilot-Passwort und keine eigene
   Zwei-Faktor-Anmeldung; das regelt Microsoft). Wer nicht eingetragen ist, kommt nicht hinein – auch nicht mit
   einem gültigen Firmenkonto. Beim ersten Anmelden verknüpft PauschPilot das Microsoft-Konto fest mit dem Benutzer
   (Protokolleintrag); wird die Adresse später einem anderen Microsoft-Konto gegeben, lehnt PauschPilot ab, bis die
   Adresse neu eingetragen ist. `admin` kann sich immer auch mit Passwort anmelden – als Notzugang, falls Microsoft
   nicht erreichbar ist oder der Schlüssel abgelaufen ist. Rollen und Rechte bleiben in PauschPilot.

## 11. Lizenzen, Haftung und Urheberrecht

### Lizenz von PauschPilot

PauschPilot ist kostenlos, und der Quellcode ist offen einsehbar. Es gilt die
[PolyForm Shield License 1.0.0](https://polyformproject.org/licenses/shield/1.0.0) – der vollständige Text steht in
der Datei `LICENSE`.

**Das darfst du:**

- PauschPilot kostenlos nutzen – auch im Unternehmen und für die Reisen deiner Mitarbeiter
- PauschPilot auf deinem eigenen Server betreiben, zum Beispiel auf dem NAS im Büro
- den Quellcode lesen, anpassen und erweitern
- Kopien weitergeben, unverändert oder angepasst – zusammen mit dem Lizenztext und dem Copyright-Hinweis

**Das ist nicht erlaubt:**

- PauschPilot oder eine abgewandelte Fassung als Produkt oder Dienst anbieten, der mit PauschPilot konkurriert –
  egal ob verkauft, als Online-Dienst oder kostenlos
- Lizenz- und Copyright-Hinweise entfernen

Name und Logos von PauschPilot sind von der Lizenz nicht erfasst (siehe „Hinweis zu Name und Logo“). Rechtlich
verbindlich ist allein der englische Text in `LICENSE`; diese Zusammenfassung dient nur der Orientierung. Wer
PauschPilot anders nutzen möchte, kann sich gern melden.

### Verwendete Open-Source-Software

Im Konto-Menü unter **Über PauschPilot** stehen der Haftungsausschluss, die Lizenz von PauschPilot und alle
verwendeten Open-Source-Komponenten mit Version, Lizenz und vollständigem Lizenztext (Flask, Werkzeug, Jinja2,
MarkupSafe, itsdangerous, click, blinker, waitress, ReportLab, Pillow, charset-normalizer, pypdf, Python).
Die Texte liegen zusätzlich in `rk/daten/lizenzen/`.

Die Texterkennung für Bewirtungsbelege ist Teil von PauschPilot und läuft im Browser: Tesseract.js mit dem Rechenkern
tesseract.js-core und den Sprachdaten Deutsch und Englisch (alle Apache-2.0; der Rechenkern enthält Leptonica, libjpeg,
giflib, libpng, LibTIFF, libwebp, zlib, OpenLibm sowie die Emscripten-Laufzeit mit musl). Die Dateien liegen in
`rk/static/ocr/`; geholt und aktualisiert werden sie mit `python werkzeuge/ocr_holen.py`.

Die PDF-Ansicht in der App auf dem Home-Bildschirm (iPhone, iPad) nutzt pdf.js von Mozilla (pdfjs-dist, Apache-2.0)
mit den Ersatzschriften Foxit (BSD-3-Clause), OpenJPEG (BSD-2-Clause), dem JBIG2-Decoder aus PDFium (BSD-3-Clause),
qcms (MIT), einem Farbprofil (CC0) und core-js (MIT). Die Dateien liegen in `rk/static/pdfjs/`; geholt und
aktualisiert werden sie mit `python werkzeuge/pdfjs_holen.py`.

Das Ortsverzeichnis für den Ländervorschlag (`rk/daten/orte.csv.gz`) ist ein Auszug aus
[GeoNames](https://www.geonames.org/), Lizenz [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.de).
Geändert: nur Orte ab 5.000 Einwohnern und lateinische Schreibweisen, Namen vereinfacht, Einwohnerzahlen gerundet.

Die Windows-App bringt für ihr Fenster weitere Pakete mit
(pywebview mit den WebView2-Dateien von Microsoft, pythonnet, clr_loader, cffi, pycparser, bottle, proxy_tools,
typing_extensions); sie stehen in der App ebenfalls unter **Über PauschPilot**. Setup und Deinstallation der
Windows-App sind mit NSIS (zlib-Lizenz) erstellt; dessen Lizenztext liegt dort im Ordner `Lizenzen`.

### Impressum und Urheberrecht

PauschPilot – Copyright © 2026

Stephan Wirth – Kontakt und Anschrift im Impressum unter https://pauschpilot.de/impressum/

Das Urheberrecht an PauschPilot (Programmcode, Gestaltung, Name und Logos) liegt bei Stephan Wirth. Für die
verwendete Open-Source-Software gelten die Lizenzen ihrer Urheber (siehe oben).

### Hinweis zu Name und Logo

Der Name „PauschPilot“ und die verwendeten Logos wurden nach bestem Wissen und Gewissen ausgewählt und gestaltet.
Im Rahmen einer vorläufigen Internetrecherche haben wir keine konkreten Hinweise auf eine Verletzung fremder Urheber-
oder Markenrechte festgestellt. Eine vollständige rechtliche Prüfung ist damit nicht verbunden.

Sollten Sie der Auffassung sein, dass unser Name oder eine verwendete Grafik Ihre Rechte verletzt, bitten wir um einen
nachvollziehbaren Hinweis über die im Impressum angegebenen Kontaktdaten. Bitte benennen Sie das betroffene Element und
das von Ihnen geltend gemachte Recht, damit wir den Sachverhalt prüfen können.

Wir nehmen begründete Hinweise ernst und streben eine sachliche, möglichst außergerichtliche Klärung an.

## 12. Website, Fehler und Wünsche

- Website: <https://pauschpilot.de>
- Fehler, Wünsche und Anfragen zu Anpassungen: <mayday@pauschpilot.de>
- Sicherheitslücken bitte vertraulich melden, nicht als öffentliches Issue – wie, steht in der
  [`SECURITY.md`](SECURITY.md).
- PauschPilot ist kostenlos und bleibt es. Wenn dir die App Zeit und Nerven spart, kannst du sie freiwillig
  unterstützen – ohne Gegenleistung für Support oder Funktionen:
  - mit einem Kaffee: <https://buymeacoffee.com/pauschpilot.de>
  - mit einem Lego-Set für mein Kind:
    [Lego-Wunschliste auf Amazon](https://www.amazon.de/hz/wishlist/ls/33YJGGSD7GD6N?ref_=wl_share)

In der App stehen Website und Mail-Adresse auf der Seite **Über PauschPilot**, in der Hilfe und in der Fußzeile. Ändern lassen sie
sich an einer Stelle: `KONTAKT` in `rk/__init__.py`. Der Link zu Buy me a coffee steht auf der Seite **Über PauschPilot**.

---

*Hinweis:* Die App rechnet nach bestem Wissen nach den 2026 geltenden Regeln, ersetzt aber keine
Steuerberatung. Im Zweifel entscheidet dein Steuerberater.

**Technik:** Python 3.12, Flask, SQLite, ReportLab, Waitress. Port im Container: 8000. Daten: `/data`.
Start im Container über `start.sh` (richtet die Python-Pakete im Volume `venv` ein und baut sie bei Bedarf neu auf).
Startpasswort des Kontos `admin` über die Umgebungsvariable `RK_PASSWORT` (mindestens 10 Zeichen; leer, bekannt
wie `BitteAendern` oder zu kurz = keine Anmeldung; muss bei der ersten Anmeldung geändert werden). Hinter einem
Reverse Proxy `RK_PROXY` = Anzahl der Proxys, mit HTTPS zusätzlich `RK_HTTPS` = `ja` (sicheres Cookie, HSTS).
Anmeldung mit Microsoft: `RK_ENTRA_TENANT`, `RK_ENTRA_CLIENT_ID`, `RK_ENTRA_SECRET`, optional `RK_ADRESSE`
(OpenID Connect mit PKCE, ohne zusätzliches Paket; siehe `rk/entra.py`).
Tests: `python -m pytest tests/`.

**Schutz vor fremden Anfragen:** Jedes Formular, das etwas ändert, trägt ein geheimes Prüfzeichen aus der Sitzung;
fehlt es oder kommt die Anfrage laut Browser von einer anderen Seite (auch von einem anderen Dienst auf demselben
Server), lehnt PauschPilot sie ab. Abmelden geht nur über den Knopf. Alle Seiten haben eine Content-Security-Policy
(nur eigene Skripte, nicht in fremde Seiten einbettbar); die Vorlagen enthalten deshalb keine Skripte und keine
`onclick`-Attribute – Skripte liegen in `rk/static/`.
Wer das Image lieber selbst baut statt aus Git zu laden: Das `Dockerfile` liegt im Repo; oben in der Datei steht,
wie man es baut und startet (Startpasswort `RK_PASSWORT` nicht vergessen).
