# Sicherheitslücken melden

Danke, dass du hilfst, PauschPilot sicherer zu machen.

**Bitte melde Sicherheitslücken vertraulich und nicht als öffentliches Issue.**

- Am liebsten über GitHub: im Repo unter **Security** → **Report a vulnerability**
  (<https://github.com/pauschpilot/PauschPilot/security/advisories/new>).
- Oder per E-Mail an <kontakt@pauschpilot.de> mit dem Betreff „Sicherheit“.

Hilfreich sind die betroffene Version (steht in der App unter **Über PauschPilot**), die Schritte zum Nachstellen
und was jemand mit der Lücke erreichen könnte.

## Wie es weitergeht

- Du bekommst in der Regel innerhalb einer Woche eine Antwort.
- Bestätigte Lücken werden vorrangig behoben und mit einer eigenen Version veröffentlicht.
- Bitte veröffentliche Details erst, wenn die korrigierte Version erschienen ist. Auf Wunsch wirst du in den
  Versionshinweisen genannt.

## Unterstützte Versionen

Korrekturen gibt es nur für die jeweils neueste Version. Mit der mitgelieferten `docker-compose.yml` holt sich
PauschPilot die neueste Version bei jedem Neustart des Projekts automatisch. Wer mit `GIT_BRANCH` auf eine
Versionsmarke festgelegt hat (siehe README, Abschnitt 9), bekommt Korrekturen erst, wenn er die Nummer ändert.

## Bewusste Entscheidungen im Betrieb

- **Images ohne festen Digest** (`python:3.12-slim`, `alpine/git`): So kommen Sicherheitskorrekturen von Python
  und Debian bzw. Alpine mit dem nächsten Neustart an, ohne dass jemand die Compose-Datei ändern muss.
- **Pakete mit festen Versionen, aber ohne Hashes:** `requirements.txt` legt jede Version fest. Neue Versionen
  kommen nur nach Prüfung (pip-audit) und mit allen Tests, in der Regel einmal im Monat, bei Lücken sofort.
- **Container-Rechte:** Beide Container laufen mit `no-new-privileges`, Rechte, die PauschPilot nie braucht, sind
  abgeschaltet. Nicht alle, weil PauschPilot auf manchen Servern den Datenordner `data` beschreiben muss, der
  einem anderen Benutzer gehört.
- **Größe von Anfragen:** Sicherungen bis 1 GB lassen sich einspielen. PauschPilot nimmt so große Uploads nur von
  angemeldeten Unternehmern an (alle anderen: 50 MB). Der eingebaute Webserver legt aber jede Anfrage bis zu dieser
  Größe in eine temporäre Datei, bevor PauschPilot sie prüft und ablehnt – auch ohne Anmeldung. Die Datei verschwindet
  nach der Anfrage wieder. Wer PauschPilot aus dem Internet erreichbar macht, begrenzt die Größe von Anfragen
  deshalb am Reverse Proxy (README, Abschnitt 1).
- **Zugangstoken für private Git-Server** stehen nie in der Adresse, in der Prozessliste oder in `.git/config`.
