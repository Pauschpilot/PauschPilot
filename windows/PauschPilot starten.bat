@echo off
rem PauschPilot auf diesem PC starten (Windows-Paket).
rem Dieses Fenster offen lassen, solange du mit PauschPilot arbeitest. Zum Beenden das Fenster schliessen.
title PauschPilot
cd /d "%~dp0"
if not exist "%~dp0python\python.exe" (
  echo.
  echo FEHLER: Der Ordner "python" fehlt.
  echo Bitte das ZIP vollstaendig entpacken und PauschPilot aus dem entpackten Ordner starten,
  echo nicht direkt aus dem ZIP heraus.
  echo.
  pause
  exit /b 1
)
"%~dp0python\python.exe" -I "%~dp0app\start_lokal.py" %*
if errorlevel 1 pause
