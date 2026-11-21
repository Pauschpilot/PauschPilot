# PauschPilot – Die clevere Abrechnung von Verpflegungspauschalen

Eine kleine Web-App für deinen eigenen Server – zum Beispiel das NAS im Büro. Du und deine Mitarbeiter tragen
Geschäftsreisen ein, die App rechnet die
Verpflegungspauschalen nach § 9 Abs. 4a EStG aus und erstellt je Person und Monat:

- eine **PDF-Abrechnung** (Eigenbeleg mit Einzelnachweis je Tag, zum Unterschreiben) und
- einen **DATEV-Buchungsstapel** (`EXTF_…csv`), den dein Steuerberater direkt einlesen kann.

Beides gibt es auch zusammen als ZIP – zum Hochladen in DATEV Unternehmen online oder per E-Mail an die Kanzlei.

---

## 1. Installation (einmalig, ca. 10 Minuten)

Voraussetzung: ein Rechner, ein NAS oder ein kleiner Linux-Server mit Docker und Docker Compose. Auf den Server
kommt nur die `docker-compose.yml` – das Programm selbst holt sich PauschPilot bei jedem Start von GitHub
(<https://github.com/pauschpilot/PauschPilot>, Zweig `main`). Dort liegt immer die aktuelle, getestete Version.

1. **Ordner anlegen:** Auf dem Server einen Ordner `pauschpilot` anlegen, zum Beispiel dort, wo deine anderen
   Docker-Projekte liegen.
2. **Projekt anlegen:** Die `docker-compose.yml` aus diesem Repo in den Ordner legen und bei `RK_PASSWORT` ein
   Startpasswort eintragen.
   - Starten: in der Docker-Oberfläche des Servers ein Compose-Projekt mit diesem Ordner anlegen und starten –
     oder im Ordner `docker compose up -d` ausführen.

   Beim ersten Start lädt der Server das Programm von GitHub und installiert die nötigen Pakete
   (dauert ein bis zwei Minuten, braucht Internet). Danach startet PauschPilot.
   Bei späteren Starts prüft PauschPilot die Pakete nur noch kurz.
3. **Öffnen:** Im Browser die Adresse des Servers mit Port 8091 aufrufen (z. B. `http://192.168.1.20:8091`) und
   mit dem Benutzernamen **`admin`** und dem Startpasswort anmelden. PauschPilot verlangt dann sofort ein eigenes
   Passwort.

Optional:
- **Eigene Adresse:** im Reverse Proxy des Servers eintragen, z. B.
  Quelle `https://pauschpilot.meine-firma.de`, Ziel `http://localhost:8091`.
- **Überwachung** (z. B. Uptime Kuma): HTTP-Monitor auf `http://<Adresse des Servers>:8091/health`
  (antwortet mit `ok`).
- **Dashboard** (z. B. Dashy): Link auf die Adresse oben eintragen.
- Port belegt? In der `docker-compose.yml` die linke Zahl bei `8091:8000` ändern.
- **Eigene Kopie auf einem privaten Git-Server** (Forgejo, Gitea, GitLab …): in der `docker-compose.yml` bei
  `GIT_REPO` deren Adresse eintragen, dazu bei `GIT_BENUTZER` und `GIT_TOKEN` einen Zugangstoken mit Leserecht.

## 2. Erste Einrichtung in der App

Oben rechts sitzt das Konto-Menü (Kreis mit deinen Initialen). Dort trennt PauschPilot wie übliche
Web-Anwendungen zwischen **Persönlich** (Profil und Passwort) und **System** (Systemeinstellungen, Benutzer,
Pauschalen, Sicherung – nur für Unternehmer). Ganz unten stehen „Über PauschPilot“ und „Abmelden“.

Links neben dem Konto-Menü führt **Hilfe** zu einer Seite, die alle Bereiche erklärt – zugeschnitten auf die Rolle
der angemeldeten Person, mit Suchfeld, den geltenden Beträgen und häufigen Fragen. Gib den Link ruhig deinen
Mitarbeitern beim Anlegen des Zugangs mit.

Zuerst unter **Profil und Passwort** deinen Namen und deinen Steuersatz (für die Statistik) eintragen,
dann unter **Systemeinstellungen**:

1. Unter **Firma** Firmenname und Anschrift eintragen und das Firmenlogo hochladen – einmal für die
   Kopfzeile (helle Fassung für den dunkelblauen Hintergrund) und einmal für die PDF-Abrechnung (normale
   Fassung).
2. **Abrechnungsart** wählen:
   - *Unternehmer bzw. Gesellschafter* (Einzelunternehmen, Kommanditist einer GmbH & Co. KG …) → Betriebsausgaben,
     Standardkonten SKR 03 **4674** / SKR 04 **6674**.
   - *Angestellter Geschäftsführer* (GmbH zahlt dir die Pauschalen steuerfrei) → Konten 4664 / 6664,
     zusätzlich sind Übernachtungspauschalen möglich.
3. **Kontenrahmen** (SKR 03 oder 04) wählen und auf „Standardkonten eintragen“ klicken – einmal für die
   Reisen der Unternehmer und einmal für die Reisen der Mitarbeiter (SKR 03 4664 / 4668 / 4666 gegen 1200,
   SKR 04 6664 / 6668 / 6660 gegen 1800).
4. **DATEV:** Berater- und Mandantennummer eintragen – beides bekommst du von deinem Steuerberater.
   Ohne diese Nummern lässt sich die CSV in DATEV nicht einlesen.
5. **Farben** (optional): eine Vorlage wählen oder Kopfzeile, Akzent- und Zweitfarbe selbst festlegen, z. B. in
   den Firmenfarben. Die Wirkung siehst du sofort; PauschPilot lehnt Farben ab, mit denen Schrift schlecht lesbar
   wäre, und schlägt eine passende Variante vor. Die Zweitfarbe färbt auch die Überschriften neuer PDFs.
   Warnhinweise, Diagramme und die Tagesmarkierungen behalten ihre festen Farben.

**Tipp:** Schick deinem Steuerberater einmal die erste Abrechnung und frag, ob die Konten und das
Gegenkonto so passen und ob er lieber eine Buchung je Reise oder eine Sammelbuchung je Monat möchte.

## 3. Benutzer und Rollen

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
Reisen der anderen ab. Ihre eigenen Reisen gibt ein Unternehmer frei (Vier-Augen-Prinzip). Im Verlauf jeder Reise
steht, wer sie freigegeben hat, z. B. „von Anna Assistent (Assistenz)“. Du kannst weiterhin selbst freigeben.

- Reisen von Mitarbeitern (Rollen Nutzer und Assistenz) werden als **steuerfreie Erstattung** (§ 3 Nr. 16 EStG) abgerechnet, auf die
  Mitarbeiterkonten gebucht, und Übernachtungspauschalen sind möglich. Im Buchungstext steht der Name
  (z. B. „VMA E. Musterfrau Paris …“), das PDF hat eine zweite Unterschriftszeile für den Arbeitgeber und listet
  jede pauschale Übernachtung mit Land und Betrag.
- Jede Abrechnung gilt für **eine Person**. Als Unternehmer wählst du unter „Abrechnung“ oben, für wen.
- Überschneidungen und die Dreimonatsfrist prüft PauschPilot je Person.
- Wer gegangen ist, wird **deaktiviert** (Haken „Zugang aktiv“ entfernen). Die Reisen bleiben erhalten.
  Löschen geht nur bei Benutzern ohne Reisen.
- Es bleibt immer mindestens ein aktiver Unternehmer; die eigene Rolle kann man nicht ändern.
- Im Protokoll unter „Sicherung und Protokoll“ steht bei jeder Änderung, wer sie gemacht hat.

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
Die App zeigt sofort jeden Tag mit Pauschale. Gestellte Mahlzeiten (Hotelfrühstück, vom Kunden bezahltes
Essen) hakst du je Tag an – die Kürzung wird automatisch abgezogen. Kilometer mit dem eigenen Pkw sind optional.

**Einmal im Monat:**
„Abrechnung“ → Person und Monat wählen → Reisen „Zur Freigabe“ prüfen → „PDF-Vorschau ansehen“ →
„Abrechnung erstellen“ → „beides als ZIP“ herunterladen und an den Steuerberater geben (DATEV Unternehmen
online oder E-Mail). Das PDF ausdrucken, unterschreiben und zu den Belegen nehmen – oder digital ablegen
(z. B. in Paperless). In die Abrechnung kommen bei Mitarbeitern nur freigegebene Reisen.

**Storno einer Abrechnung:** Ist doch ein Fehler drin, die Abrechnung stornieren. Sie bleibt mit dem Vermerk
„storniert“ im Verlauf; ihr PDF bekommt ein STORNIERT-Wasserzeichen (das Original bleibt unverändert gespeichert),
und es entsteht eine **DATEV-Storno-Datei**, die die ursprünglichen Buchungen wieder aufhebt, falls der
Steuerberater sie schon gebucht hatte. Reisen von Mitarbeitern bleiben danach freigegeben (fehlerhafte einzeln
stornieren), deine eigenen Reisen werden wieder Entwürfe.

**Löschen:** Nur Entwürfe, die noch nie festgeschrieben waren. Alles andere bleibt dauerhaft erhalten
(GoBD: der ursprüngliche Inhalt muss nachvollziehbar bleiben) und wird bei Bedarf storniert.

**Erstattung vom Firmenkonto:** unter „Abrechnung“ (je Reise und je Abrechnung) und auf der Seite einer
freigegebenen Reise („Als erstattet vermerken“). Oben unter „Abrechnung“ steht, wie viel für die gewählte Person
noch nicht erstattet ist. Der Haken einer Abrechnung vermerkt alle ihre Reisen auf einmal (bei einzelnen schon
erstatteten steht „teilweise“). Mitarbeiter-Reisen lassen sich erst nach der Freigabe als erstattet vermerken.
Den Haken setzen nur Unternehmer; Mitarbeiter sehen den Stand an der Ampel („Erstattet“).

**Personenauswahl:** Über die Auswahl neben der Jahreszahl siehst du die Reisen einzelner Mitarbeiter oder aller.
PauschPilot merkt sich die Auswahl: Nach „Zurück“, nach dem Speichern und beim Wechsel zwischen Reisen und
Abrechnung bleibt die gewählte Person eingestellt. (Buchhalterisch ist die Überweisung an dich bei der
Unternehmer-Variante eine Privatentnahme – im Zweifel mit dem Steuerberater abstimmen.)

**Statistik:** Unter „Statistik“ siehst du je Jahr die Pauschalen pro Monat, Reisetage nach Art,
deine häufigsten Reiseziele und Länder – und als Unternehmer, wie viel Steuern du dir durch die Pauschalen
sparst („nicht dem Finanzamt geschenkt“). Dafür im Profil deinen Steuersatz eintragen (Grenzsteuersatz,
Standard 40 %); das Ergebnis ist eine Schätzung. Der Reiter **Mitarbeiter** fasst die Reisen aller
Mitarbeiter zusammen, mit Summe, offenen Erstattungen und einer Rangliste je Person.

## 6. Welche Regeln die App kennt

- Inland 2026: **14 €** bei mehr als 8 Stunden (eintägig) sowie für An- und Abreisetag, **28 €** je vollem Tag.
- Ausland: Länder- und Städtesätze aus dem **BMF-Schreiben vom 05.12.2025** (gültig ab 01.01.2026).
  Nicht aufgeführte Länder bekommen den Satz für Luxemburg.
- Kürzung für gestellte Mahlzeiten: Frühstück 20 %, Mittag- und Abendessen je 40 % des 24-Stunden-Satzes
  (im Ausland des jeweiligen Landes). Nie unter 0 €.
- Eintägige Reise über Mitternacht ohne Übernachtung: Abwesenheit wird zusammengerechnet.
- Mehrere Reisen derselben Person am selben Tag: Zeiten werden zusammengerechnet bzw. es zählt nur der höhere Pauschbetrag.
- Übernachtungspauschalen (Übernachtung ohne Hotelrechnung) nur bei Erstattung an Arbeitnehmer (Mitarbeiter,
  angestellter Geschäftsführer). Jede Nacht wird in der Tagestabelle in der Spalte „Nacht“ angehakt und bekommt den
  Satz des Landes, in dem übernachtet wurde (Inland 20 €, Ausland laut BMF-Tabelle).
- Mehrere Länder auf einer Reise: Land je Tag wählbar (maßgeblich ist der Ort, der vor 24 Uhr zuletzt
  erreicht wurde; am Rückreisetag der letzte Tätigkeitsort im Ausland).
- Kilometerpauschale eigener Pkw: 0,30 €/km (einstellbar).
- **Dreimonatsfrist:** Die App gibt einen Hinweis, wenn du seit über drei Monaten regelmäßig am selben Ort bist.
  Sie kürzt dann aber nicht selbst – das bitte mit dem Steuerberater klären.

Nicht enthalten: Hotel-, Bahn- und Flugrechnungen. Die buchst du wie bisher mit Beleg (Vorsteuer!).

## 7. Pauschalen fürs nächste Jahr

Das BMF veröffentlicht die neuen Auslandssätze meist im Dezember. Dann im Konto-Menü unter **Pauschalen**:
„Neues Jahr anlegen“ (Kopie des Vorjahres) und die geänderten Werte anpassen – oder eine CSV importieren.
Solange für ein Jahr keine Werte hinterlegt sind, rechnet die App mit dem Vorjahr und zeigt einen Hinweis.

## 8. Sicherung

Alle Daten liegen im Ordner `data` neben der `docker-compose.yml` (Datenbank mit Benutzern und alle erstellten
PDFs/CSVs). Nimm diesen Ordner in die regelmäßige Datensicherung des Servers auf. Zusätzlich gibt es in der App im Konto-Menü unter **Sicherung und Protokoll** einen
Download als ZIP und die Wiederherstellung daraus.

## 9. Neue Version installieren

Neue Versionen von PauschPilot erscheinen auf GitHub. Jede Version ist getestet und bringt die Updates der
verwendeten Pakete gleich mit – darum musst du dich nicht selbst kümmern.

Um die neueste Version zu bekommen, das Projekt **stoppen** und wieder **starten** – in der Docker-Oberfläche des
Servers oder im Ordner mit `docker compose down` und danach `docker compose up -d`. Beim Start holt sich
PauschPilot die neueste Version. Deine Daten im Ordner `data` bleiben erhalten.

Welche Version läuft, steht in der App unter **Über PauschPilot** und im Protokoll des Containers
`pauschpilot-code` (Zeile „PauschPilot-Stand“).

**Python-Version wechseln:** In der `docker-compose.yml` bei `pauschpilot` das Image ändern (zum Beispiel
`python:3.14-slim` statt `python:3.12-slim`) und das Projekt neu starten. PauschPilot merkt den Wechsel und
installiert seine Pakete beim Start automatisch neu (braucht Internet, dauert ein bis zwei Minuten). Klappt das
nicht, steht im Protokoll des Containers `pauschpilot`, was zu tun ist – im Zweifel wieder `python:3.12-slim`
eintragen und neu starten. Deine Daten im Ordner `data` sind davon nie betroffen.

## 10. Passwort

- Ändern: Konto-Menü oben rechts → **Profil und Passwort**. Danach gilt nur noch das neue Passwort; andere Geräte
  werden abgemeldet.
- Mitarbeiter hat es vergessen: Unter **Benutzer** → Bearbeiten ein neues Startpasswort vergeben.
- Du (admin) hast es vergessen: In der `docker-compose.yml` des Projekts die Zeile `RK_PASSWORT_ZURUECKSETZEN: "ja"`
  aktivieren (das `#` davor entfernen), Projekt neu starten und mit `admin` und dem Startpasswort (`RK_PASSWORT`)
  anmelden. Das Konto `admin` ist danach wieder aktiv und Unternehmer. Die Zeile anschließend wieder auskommentieren.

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
- PauschPilot unterstützen: <https://buymeacoffee.com/pauschpilot.de>

In der App stehen Website und Mail-Adresse auf der Seite **Über PauschPilot**, in der Hilfe und in der Fußzeile. Ändern lassen sie
sich an einer Stelle: `KONTAKT` in `rk/__init__.py`. Der Spenden-Link steht auf der Seite **Über PauschPilot**.

---

*Hinweis:* Die App rechnet nach bestem Wissen nach den 2026 geltenden Regeln, ersetzt aber keine
Steuerberatung. Im Zweifel entscheidet dein Steuerberater.

**Technik:** Python 3.12, Flask, SQLite, ReportLab, Waitress. Port im Container: 8000. Daten: `/data`.
Start im Container über `start.sh` (richtet die Python-Pakete im Volume `venv` ein und baut sie bei Bedarf neu auf).
Startpasswort des Kontos `admin` über die Umgebungsvariable `RK_PASSWORT` (leer = `admin`, muss bei der
ersten Anmeldung geändert werden). Tests: `python -m pytest tests/`.
Wer das Image lieber selbst baut statt aus Git zu laden: Das `Dockerfile` liegt im Repo.
