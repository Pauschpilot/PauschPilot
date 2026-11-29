# PauschPilot als fertiges Image – nur für alle, die das Image lieber selbst bauen, statt es wie in der
# docker-compose.yml bei jedem Start aus Git zu laden. Beide Wege verhalten sich gleich:
#   - gleiche Python-Version (3.12) und dieselben Pakete aus requirements.txt
#   - Zeitzone Europe/Berlin (die Compose-Datei nimmt die Uhrzeit des Servers)
#   - Statusabfrage /health (antwortet nur „ok“, wenn auch die Datenbank antwortet)
#   - ohne Startpasswort kommt niemand hinein: beim Start RK_PASSWORT setzen (mindestens 10 Zeichen), z. B.
#     docker build -t pauschpilot . && docker run -d -p 8091:8000 -v ./data:/data -e RK_PASSWORT=… \
#       --security-opt no-new-privileges:true pauschpilot
# Neue Version = Image neu bauen. Die Daten liegen im Volume /data.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Berlin \
    RK_DATEN=/data \
    PORT=8000

RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY rk ./rk
COPY run.py LICENSE ./

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=4)" || exit 1

CMD ["python", "run.py"]
