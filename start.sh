#!/bin/sh
# PauschPilot – Start im Container (wird von der docker-compose.yml aufgerufen).
#
# Die Python-Pakete (Flask, ReportLab usw.) liegen im Volume /venv, damit sie nicht bei
# jedem Start neu geladen werden müssen. Dieses Skript prüft vor jedem Start, ob sie noch
# zur Python-Version und zum System des Containers passen. Wenn nicht – zum Beispiel nach
# einem Wechsel von python:3.12-slim auf eine neuere Version – oder wenn die Umgebung
# beschädigt ist, baut es sie automatisch neu auf. Deine Daten in /data berührt es nie.
#
# Liegt im Repo, damit Änderungen an der Startlogik mit dem normalen Neustart des
# Projekts auf den Server kommen – die docker-compose.yml muss dafür nicht angefasst werden.

set -eu

VENV=/venv
APP=/app
KENNUNG_DATEI="$VENV/.pauschpilot-python"

fehler() {
  echo
  echo "FEHLER: $1"
  echo
  exit 1
}

command -v python >/dev/null 2>&1 \
  || fehler "Im Container gibt es kein Python. In der docker-compose.yml muss bei pauschpilot ein Python-Image stehen (z. B. python:3.12-slim)."
[ -f "$APP/requirements.txt" ] \
  || fehler "$APP/requirements.txt fehlt. Wurde das Programm geladen? Protokoll von pauschpilot-code pruefen."

# Kennung der Python-Umgebung: Version, System/Prozessor und C-Bibliothek, z. B. "3.12 linux-x86_64 glibc".
KENNUNG=$(python -c 'import platform, sys, sysconfig; print("%d.%d %s %s" % (sys.version_info[0], sys.version_info[1], sysconfig.get_platform(), platform.libc_ver()[0] or "andere"))')
BISHER=""
[ -f "$KENNUNG_DATEI" ] && BISHER=$(cat "$KENNUNG_DATEI" 2>/dev/null || true)

if [ "$BISHER" != "$KENNUNG" ] || ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
  if [ -z "$BISHER" ]; then
    echo "Richte die Python-Umgebung ein ($KENNUNG) ..."
  elif [ "$BISHER" != "$KENNUNG" ]; then
    echo "Python hat sich geaendert ($BISHER -> $KENNUNG): Pakete werden neu installiert ..."
  else
    echo "Python-Umgebung ist beschaedigt: wird neu aufgebaut ..."
  fi
  mkdir -p "$VENV"
  # Nur den Inhalt leeren – /venv selbst ist das Volume und bleibt stehen. Geleert wird nur eine eigene
  # Python-Umgebung (oder ein leerer Ordner), nie ein Ordner mit fremden Dateien – etwa wenn venv versehentlich
  # auf einen Ordner des Servers zeigt.
  if [ -n "$(ls -A "$VENV" 2>/dev/null)" ] && [ ! -f "$VENV/pyvenv.cfg" ] && [ ! -f "$KENNUNG_DATEI" ]; then
    fehler "Im Ordner fuer die Python-Pakete ($VENV) liegen fremde Dateien. Bitte dafuer ein leeres Volume oder einen leeren Ordner verwenden."
  fi
  find "$VENV" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
  python -m venv "$VENV" \
    || fehler "Die Python-Umgebung liess sich nicht anlegen. Ist das Volume venv beschreibbar?"
fi

# Bei jedem Start: fehlende oder geaenderte Pakete aus requirements.txt nachinstallieren
# (sind alle schon da, geht das in wenigen Sekunden und ohne Internet).
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-input -r "$APP/requirements.txt" \
  || fehler "Die Pakete aus requirements.txt liessen sich nicht installieren ($KENNUNG).
  - Beim ersten Start und nach einem Python-Wechsel braucht der Server Internet.
  - Wurde in der docker-compose.yml eine neue Python-Version eingetragen, gibt es dafuer
    eventuell noch nicht alle Pakete. Dann wieder python:3.12-slim eintragen und das Projekt
    neu starten - die Umgebung wird dabei automatisch passend neu aufgebaut."

# Erst nach erfolgreicher Installation merken, fuer welches Python die Umgebung gebaut ist.
# Bricht etwas vorher ab, wird beim naechsten Start einfach noch einmal neu aufgebaut.
echo "$KENNUNG" > "$KENNUNG_DATEI"

cd "$APP"
exec "$VENV/bin/python" "$APP/run.py"
